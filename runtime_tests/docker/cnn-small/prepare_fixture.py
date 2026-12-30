"""Prepare a deterministic small input inside the legacy Python 2 image."""
from __future__ import print_function
import json
import math

BATCH_SIZE = 50  # Original train_conv_net batch size.
FOLDS = 10  # Original preprocessing split count; this trial trains fold zero.
MIN_BATCHES = 6  # round(6 * .9) = 5 train batches, leaving one validation batch.
SEED = 3435  # Match the original training script's NumPy seed.

# Smallest balanced input with 300 non-test rows and no padding duplicates.
per_class = 1
while 2 * (per_class - int(math.ceil(float(per_class) / FOLDS))) < BATCH_SIZE * MIN_BATCHES:
    per_class += 1

counts = {}
for name in ('rt-polarity.pos', 'rt-polarity.neg'):
    with open(name, 'rb') as handle:
        original = handle.readlines()
    if len(original) < per_class:
        raise ValueError('Not enough source rows: ' + name)
    with open(name, 'wb') as handle:
        handle.writelines(original[:per_class])
    counts[name] = dict(original_rows=len(original), selected_rows=per_class)

path = 'process_data.py'
with open(path, 'rb') as handle:
    source = handle.read()
needle = '"split": np.random.randint(0,cv)'
if source.count(needle) != 2:
    raise ValueError('Expected the two original class split statements')
source = source.replace(needle, '"split": len(revs) % cv')
source = source.replace('import numpy as np', 'import numpy as np\nnp.random.seed(%d)' % SEED, 1)
with open(path, 'wb') as handle:
    handle.write(source)

with open('fixture-manifest.json', 'w') as handle:
    json.dump(dict(per_class=per_class, counts=counts, seed=SEED, batch_size=BATCH_SIZE,
                   folds=FOLDS, training_fold=0, expected_train_rows=300, expected_test_rows=34,
                   sampling='First rows per class; deterministic index modulo ten split; original network unchanged'),
              handle, indent=2)
print('CNN_FIXTURE=' + json.dumps(counts, sort_keys=True))
