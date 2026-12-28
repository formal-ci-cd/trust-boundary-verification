# 既存の開発imageを再利用し，追加依存はコンテナ内だけへ入れる．
FROM tbv-rust-dev:local
USER root
RUN apt-get update && apt-get install -y --no-install-recommends python3-yaml && rm -rf /var/lib/apt/lists/*
WORKDIR /repo
COPY Cargo.toml Cargo.lock ./
COPY assets ./assets
COPY src ./src
RUN cargo build --locked --offline
COPY examples/validated-transfer ./examples/validated-transfer
COPY tools/visualizer ./tools/visualizer
CMD ["python3", "tools/visualizer/server.py", "--compiler", "/tmp/target/debug/workflow-smv", "--nusmv", "/opt/nusmv/bin/NuSMV", "--host", "0.0.0.0", "--work-dir", "/results"]
