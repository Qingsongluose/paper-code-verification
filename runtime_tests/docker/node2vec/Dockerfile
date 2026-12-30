FROM python:3.11-slim-bookworm

WORKDIR /workspace/node2vec
COPY . .

# Port the 2016 reference implementation's Python 2 and pre-Gensim-4 APIs
# without changing the node2vec walk or optimization logic.
RUN python -c "from pathlib import Path; p=Path('src/node2vec.py'); s=p.read_text(); s=s.replace(\"print 'Walk iteration:'\", \"print('Walk iteration:')\").replace(\"print str(walk_iter+1), '/', str(num_walks)\", \"print(str(walk_iter+1), '/', str(num_walks))\").replace('dtype=np.int', 'dtype=int'); p.write_text(s)" \
    && python -c "from pathlib import Path; p=Path('src/main.py'); s=p.read_text(); s=s.replace('walks = [map(str, walk) for walk in walks]', 'walks = [list(map(str, walk)) for walk in walks]').replace('size=args.dimensions', 'vector_size=args.dimensions').replace('iter=args.iter', 'epochs=args.iter').replace('model.save_word2vec_format(args.output)', 'model.wv.save_word2vec_format(args.output)').replace(\"nx_G = read_graph()\", \"np.random.seed(42)\\n\timport random\\n\trandom.seed(42)\\n\tnx_G = read_graph()\"); p.write_text(s)" \
    && pip install --no-cache-dir "numpy==1.26.4" "scipy==1.12.0" "gensim==4.3.3" "networkx==2.8.8"

CMD ["sh", "-c", "mkdir -p /tmp/node2vec && python src/main.py --input graph/karate.edgelist --output /tmp/node2vec/karate.emb --dimensions 32 --walk-length 40 --num-walks 10 --window-size 5 --iter 1 --workers 1 && test -s /tmp/node2vec/karate.emb && printf 'EMBEDDING_LINES=' && wc -l < /tmp/node2vec/karate.emb && head -n 3 /tmp/node2vec/karate.emb && sha256sum /tmp/node2vec/karate.emb"]
