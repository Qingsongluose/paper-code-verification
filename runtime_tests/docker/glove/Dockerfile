FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace/glove
COPY . .

RUN make -j2 \
    && printf 'paper code experiment model data result reproducible method\ncode experiment runs model result\npaper method uses data experiment\nreproducible code produces result\nmodel training uses data code\nexperiment result supports paper method\npaper code experiment model data result reproducible method\ncode experiment runs model result\npaper method uses data experiment\nreproducible code produces result\nmodel training uses data code\nexperiment result supports paper method\n' > smoke_corpus.txt

CMD ["sh", "-c", "./build/vocab_count -min-count 1 -verbose 0 < smoke_corpus.txt > smoke.vocab && ./build/cooccur -memory 1.0 -vocab-file smoke.vocab -verbose 0 -window-size 5 < smoke_corpus.txt > smoke.cooccurrence.bin && ./build/shuffle -memory 1.0 -verbose 0 < smoke.cooccurrence.bin > smoke.cooccurrence.shuf.bin && ./build/glove -save-file smoke-vectors -threads 1 -input-file smoke.cooccurrence.shuf.bin -x-max 10 -iter 10 -vector-size 10 -binary 0 -vocab-file smoke.vocab -verbose 0 && test -s smoke-vectors.txt && printf 'VOCAB_LINES=' && wc -l < smoke.vocab && printf 'VECTOR_LINES=' && wc -l < smoke-vectors.txt && head -n 2 smoke-vectors.txt && sha256sum smoke-vectors.txt"]
