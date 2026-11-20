"""Display a read-only stream of MuJoCo generalized coordinates over noVNC."""
import json
import socket
import time

import glfw
import mujoco
import numpy as np


COLORS = [(0.18, 0.67, 0.96, 1), (0.96, 0.58, 0.16, 1),
          (0.30, 0.85, 0.51, 1), (0.80, 0.48, 0.92, 1)]


def marker(scene, kind, position, size, rgba, label=''):
    geom = scene.geoms[scene.ngeom]
    mujoco.mjv_initGeom(geom, kind, size, position, np.eye(3).ravel(), rgba)
    geom.label = label
    scene.ngeom += 1


def annotate(scene, data, status):
    if status is None:
        return 'Waiting for the inspection mission'
    points, (epoch, members, owners, completed) = status
    done = dict(completed)
    for task, (x, y) in enumerate(points):
        color = (0.65, 0.65, 0.65, 1) if task in done else COLORS[owners[task] - 1]
        marker(scene, mujoco.mjtGeom.mjGEOM_CYLINDER, (x, y, 0.005), (0.065, 0.006, 0), color)
    for index, color in enumerate(COLORS):
        pos = data.body(f'cf{index}_drone').xpos + [0.0, 0.0, 0.1]
        name = f'D{index + 1}' if index + 1 in members else f'D{index + 1} offline'
        marker(scene, mujoco.mjtGeom.mjGEOM_LABEL, pos, (0, 0, 0), color, name)
    active = '  '.join(f'D{d}' for d in members)
    return f'View {epoch}    Active: {active}    Inspected: {len(done)}/{len(points)}'


def main():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as frames, socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM) as reports:
        reports.bind(('127.0.0.1', 20851))
        reports.setblocking(False)
        status = None
        frames.bind(('127.0.0.1', 20850))
        # The simulator writes its compiled model before sending the first frame.
        packet, _ = frames.recvfrom(65535)
        model = mujoco.MjModel.from_binary_path('/tmp/crazysim-viewer.mjb')
        data = mujoco.MjData(model)
        if not glfw.init():
            raise RuntimeError('GLFW could not open the virtual display')
        try:
            window = glfw.create_window(900, 610, 'CrazySim | Four-drone inspection', None, None)
            if not window:
                raise RuntimeError('GLFW could not create the inspection viewer')
            glfw.make_context_current(window)
            glfw.swap_interval(0)
            context = mujoco.MjrContext(model, mujoco.mjtFontScale.mjFONTSCALE_100)
            scene = mujoco.MjvScene(model, maxgeom=2000)
            camera = mujoco.MjvCamera()
            camera.lookat[:] = [0.5, 0.5, 0.45]
            camera.distance, camera.azimuth, camera.elevation = 3.6, 120, -32
            options = mujoco.MjvOption()
            frames.setblocking(False)
            while not glfw.window_should_close(window):
                try:
                    while True:
                        packet, _ = frames.recvfrom(65535)
                except BlockingIOError:
                    pass
                try:
                    while True:
                        message, _ = reports.recvfrom(8192)
                        status = json.loads(message)
                except BlockingIOError:
                    pass
                data.qpos[:] = np.frombuffer(packet, dtype=data.qpos.dtype, count=model.nq)
                mujoco.mj_forward(model, data)
                mujoco.mjv_updateScene(model, data, options, None, camera,
                                       mujoco.mjtCatBit.mjCAT_ALL, scene)
                scene.flags[mujoco.mjtRndFlag.mjRND_SHADOW] = False
                scene.flags[mujoco.mjtRndFlag.mjRND_REFLECTION] = False
                width, height = glfw.get_framebuffer_size(window)
                viewport = mujoco.MjrRect(0, 0, width, height)
                caption = annotate(scene, data, status)
                mujoco.mjr_render(viewport, scene, context)
                mujoco.mjr_overlay(mujoco.mjtFont.mjFONT_NORMAL, mujoco.mjtGridPos.mjGRID_TOPLEFT,
                                   viewport, caption, '', context)
                glfw.swap_buffers(window)
                glfw.poll_events()
                time.sleep(0.1)
        finally:
            glfw.terminate()


if __name__ == '__main__':
    main()
