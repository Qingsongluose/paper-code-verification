FROM python:3.11-slim-bookworm

WORKDIR /workspace/deepwalk
COPY . .

# The repository uses collections.Iterable and the pre-Gensim-4 `size`
# argument. Both names changed in maintained Python/Gensim releases.
RUN python -c "from pathlib import Path; p=Path('deepwalk/graph.py'); s=p.read_text(); p.write_text(s.replace('from collections import defaultdict, Iterable', 'from collections import defaultdict\nfrom collections.abc import Iterable'))" \
    && python -c "from pathlib import Path; p=Path('deepwalk/skipgram.py'); s=p.read_text(); p.write_text(s.replace('from collections import Counter, Mapping', 'from collections import Counter\nfrom collections.abc import Mapping'))" \
    && python -c "from pathlib import Path; p=Path('deepwalk/__main__.py'); s=p.read_text(); p.write_text(s.replace('Word2Vec(walks, size=args.representation_size,', 'Word2Vec(walks, vector_size=args.representation_size,'))" \
    && pip install --no-cache-dir "numpy==1.26.4" "scipy==1.12.0" "gensim==4.3.3" "networkx==2.8.8" "psutil==5.9.8" "six==1.16.0" \
    && pip install --no-cache-dir --no-deps .

CMD ["sh", "-c", "deepwalk --input example_graphs/karate.adjlist --output /tmp/karate.embeddings --format adjlist --workers 1 --number-walks 10 --walk-length 40 --representation-size 32 --window-size 5 --seed 42 && test -s /tmp/karate.embeddings && printf 'EMBEDDING_LINES=' && wc -l < /tmp/karate.embeddings && head -n 3 /tmp/karate.embeddings && sha256sum /tmp/karate.embeddings"]
