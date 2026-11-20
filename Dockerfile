FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake pkg-config git ca-certificates \
    python3-pip python3-venv python-is-python3 procps iproute2 \
    xvfb x11-utils x11vnc novnc websockify fluxbox \
    libgl1-mesa-dri libgl1 libglfw3 libegl1 libopengl0 \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/crazysim-venv
ENV PATH="/opt/crazysim-venv/bin:${PATH}"
RUN python3 -m pip install --no-cache-dir --upgrade \
    pip setuptools wheel "packaging>=26.2" setuptools-scm
RUN python3 -m pip install --no-cache-dir Jinja2 mujoco numpy scipy tomli

WORKDIR /root
ARG CRAZYSIM_REV=3ec8b55da4bff887da542a9f314da825460e65be
RUN git init CrazySim && git -C CrazySim fetch --depth=1 https://github.com/gtfactslab/CrazySim.git "$CRAZYSIM_REV" \
    && git -C CrazySim checkout --detach FETCH_HEAD \
    && git -C CrazySim remote add origin https://github.com/gtfactslab/CrazySim.git
WORKDIR /root/CrazySim
RUN git submodule update --init --recursive --depth=1 crazyflie-firmware
ARG CFLIB_REV=d3639cb94bd0fc7e4e3203a36f4d9f4067f5a0b1
RUN git init crazyflie-lib-python \
    && git -C crazyflie-lib-python fetch --depth=1 https://github.com/bitcraze/crazyflie-lib-python.git "$CFLIB_REV" \
    && git -C crazyflie-lib-python checkout --detach FETCH_HEAD
RUN SETUPTOOLS_SCM_PRETEND_VERSION=0.1.31 python3 -m pip install \
    --no-cache-dir --no-build-isolation ./crazyflie-lib-python

WORKDIR /root/CrazySim/crazyflie-firmware
# Build only the firmware target. The Gazebo plugin is unnecessary for MuJoCo.
RUN cmake -S sitl_make -B sitl_make/build \
    && cmake --build sitl_make/build --target cf2 -j 4

# Send a read-only copy of swarm poses to the independent software renderer.
COPY viewer.patch /tmp/viewer.patch
RUN git -C tools/crazyflie-simulation apply /tmp/viewer.patch
ENV LP_NUM_THREADS=1
COPY swarm_viewer.py /usr/local/bin/swarm_viewer.py
COPY start-simulator.sh /usr/local/bin/start-simulator
RUN chmod +x /usr/local/bin/start-simulator && mkdir -p /root/my_code
ENV DISPLAY=:99
ENV LIBGL_ALWAYS_SOFTWARE=1
ENV PYTHONUNBUFFERED=1
CMD ["/usr/local/bin/start-simulator"]
