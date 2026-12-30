FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends g++ \
    && pip install --no-cache-dir numpy==1.26.4 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace/bhtsne
COPY . .

RUN g++ sptree.cpp tsne.cpp tsne_main.cpp -o bh_tsne -O2

CMD ["sh", "-c", "python -c \"import numpy as np; x=np.arange(120,dtype=float).reshape(30,4); np.savetxt('synthetic.tsv',x,delimiter='\\t')\" && python bhtsne.py --no_pca -d 2 -p 5 -r 42 -m 200 -i synthetic.tsv -o embedding.tsv && test -s embedding.tsv && printf 'EMBEDDING_ROWS=' && wc -l < embedding.tsv && printf 'EMBEDDING_COLUMNS=' && awk -F '\\t' 'NR==1{print NF}' embedding.tsv && sha256sum embedding.tsv"]
