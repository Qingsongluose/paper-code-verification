FROM python:2.7-slim

WORKDIR /workspace/cnn_sentence
COPY . .

# Pandas is used only to find the maximum sentence length. Removing that
# dependency keeps this legacy Python 2 test image smaller and reproducible.
# The full 10-fold/25-epoch experiment is reduced to one fold and one epoch
# for a bounded execution smoke test.
RUN python -c "p='process_data.py'; s=open(p).read(); s=s.replace('import pandas as pd', '').replace('np.max(pd.DataFrame(revs)[\"num_words\"])', 'max([r[\"num_words\"] for r in revs])'); open(p,'w').write(s)" \
    && python -c "p='conv_net_sentence.py'; s=open(p).read(); s=s.replace('r = range(0,10)', 'r = range(0,1)').replace('n_epochs=25,', 'n_epochs=1,'); open(p,'w').write(s)" \
    && pip install --no-cache-dir "numpy==1.16.6" "scipy==1.2.3" "Theano==0.7.0" \
    && printf '0 300\n' > empty-word2vec.bin

CMD ["sh", "-c", "python process_data.py empty-word2vec.bin && test -s mr.p && printf 'PICKLE_BYTES=' && wc -c < mr.p && THEANO_FLAGS=mode=FAST_COMPILE,device=cpu,floatX=float32,linker=py python conv_net_sentence.py -nonstatic -rand"]
