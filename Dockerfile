# NuSMVは従来と同じ配布物を使い，形式検証エンジンは置換しない．
FROM badouralix/nusmv@sha256:96ac90ba3ae63f9423ad26611ac4c6f8774fe383baff73bc3fbc09456246992e AS nusmv
FROM rust:1.91-bookworm@sha256:c1e5f19e773b7878c3f7a805dd00a495e747acbdc76fb2337a4ebf0418896b33 AS dependencies
RUN rustup component add rustfmt clippy
COPY --from=nusmv /opt/nusmv /opt/nusmv
ENV PATH="/opt/nusmv/bin:${PATH}" CARGO_TARGET_DIR=/tmp/target
WORKDIR /repo
COPY Cargo.toml Cargo.lock ./
RUN mkdir src && echo 'fn main() {}' > src/main.rs && cargo fetch --locked
FROM dependencies AS development
COPY . .
# ホストへ依存を導入せず，ネットワークを切ったコンテナでbuild/testできる状態にする．
RUN cargo build --locked && cargo test --locked --no-run
CMD ["bash"]
FROM debian:bookworm-slim AS runtime
COPY --from=development /tmp/target/debug/workflow-smv /usr/local/bin/workflow-smv
COPY --from=nusmv /opt/nusmv /opt/nusmv
ENV PATH="/opt/nusmv/bin:${PATH}" HOME=/tmp
WORKDIR /repo
RUN mkdir /out && chown 1000:1000 /out
USER 1000:1000
CMD ["bash"]
