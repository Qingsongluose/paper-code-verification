FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace/fasttext
COPY . .

RUN make -j2 \
    && printf '__label__positive excellent useful paper\n__label__positive clear strong result\n__label__positive reproducible code works\n__label__positive good method and experiment\n__label__negative unclear weak paper\n__label__negative missing data and code\n__label__negative experiment fails badly\n__label__negative poor unsupported result\n' > smoke.train \
    && printf '__label__positive useful reproducible result\n__label__negative weak missing experiment\n' > smoke.test \
    && printf 'useful reproducible result\nweak missing experiment\n' > smoke.predict

CMD ["sh", "-c", "./fasttext supervised -input smoke.train -output smoke-model -epoch 25 -lr 0.5 -wordNgrams 2 -dim 20 -thread 1 && ./fasttext test smoke-model.bin smoke.test && ./fasttext predict smoke-model.bin smoke.predict > predictions.txt && test -s smoke-model.bin && test -s predictions.txt && printf 'PREDICTIONS=' && tr '\n' ',' < predictions.txt && printf '\n' && sha256sum smoke-model.bin predictions.txt"]
