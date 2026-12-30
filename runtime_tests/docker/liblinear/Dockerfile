FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace/liblinear
COPY . .

RUN make -j2

CMD ["sh", "-c", "./train heart_scale heart_scale.model && ./predict heart_scale heart_scale.model predictions.txt && test -s heart_scale.model && test -s predictions.txt && printf '\nMODEL_BYTES=' && wc -c < heart_scale.model && printf 'PREDICTION_LINES=' && wc -l < predictions.txt"]
