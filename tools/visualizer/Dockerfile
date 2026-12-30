# syntax=docker/dockerfile:1
FROM rust:1.91-bookworm@sha256:c1e5f19e773b7878c3f7a805dd00a495e747acbdc76fb2337a4ebf0418896b33 AS compiler
WORKDIR /build
COPY Cargo.toml Cargo.lock ./
COPY assets ./assets
COPY src ./src
RUN cargo build --locked --release

FROM compiler AS nusmv
RUN curl -fLSs --retry 3 --max-time 180 https://nusmv.fbk.eu/distrib/2.7.0/NuSMV-2.7.0-linux64.tar.xz -o /tmp/solver.tar.xz && \
    echo "880ad2f8d99e80bbd1e9d14771ef58409486342402041d43b0a87055d40d2d05  /tmp/solver.tar.xz" | sha256sum -c - && \
    mkdir /opt/nusmv && tar -xJf /tmp/solver.tar.xz -C /opt/nusmv --strip-components=1 NuSMV-2.7.0-linux64/bin/NuSMV

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3-yaml && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=compiler /build/target/release/workflow-smv /usr/local/bin/
COPY --from=nusmv /opt/nusmv /opt/nusmv
COPY examples/validated-transfer/*.yml examples/validated-transfer/*.json ./examples/validated-transfer/
COPY tools/visualizer/server.py tools/visualizer/scan.py tools/visualizer/model.py tools/visualizer/examples.py ./tools/visualizer/
COPY tools/visualizer/static ./tools/visualizer/static
ENV HOME=/tmp PATH="/opt/nusmv/bin:${PATH}"
USER 1000:1000
EXPOSE 8766
CMD ["python3","-B","tools/visualizer/server.py","--compiler","/usr/local/bin/workflow-smv","--nusmv","/opt/nusmv/bin/NuSMV","--host","0.0.0.0","--port","8766","--work-dir","/tmp/lens"]
