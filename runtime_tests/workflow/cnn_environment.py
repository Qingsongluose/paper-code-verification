"""The measured small-data/C execution policy for the registered legacy CNN."""
import base64
import hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
FLAGS='mode=FAST_RUN,device=cpu,floatX=float32,linker=cvm'
FIXTURE_SCRIPT=ROOT/'runtime_tests/docker/cnn-small/prepare_fixture.py'
COMPILER_INSTRUCTIONS='''# Debian 10's matching compiler is available in the official archive.
RUN printf 'deb https://archive.debian.org/debian buster main\\n' > /etc/apt/sources.list \\
    && apt-get -o Acquire::Check-Valid-Until=false update \\
    && apt-get install -y --no-install-recommends g++ \\
    && rm -rf /var/lib/apt/lists/*
'''


def changes():
    return [dict(kind='environment',description=
        'Install matching Debian 10 g++ and use Theano FAST_RUN/cvm C execution on CPU, float32; keep 1 CPU, 512 MB and 180 seconds.'),
        dict(kind='test_material',description=
        'Use first 167 sentences per class, 334 total, index modulo ten splits and NumPy seed 3435. '
        'Fold zero has 300 training/validation rows (five training batches plus one validation batch of 50) and 34 test rows. '
        'Keep the original 300-dimensional embeddings, filter widths 3/4/5, 100 feature maps and one epoch/fold. '
        'Fixture script SHA-256: '+hashlib.sha256(FIXTURE_SCRIPT.read_bytes()).hexdigest())]


def adapt_dockerfile(template):
    if template.count('RUN python -c')!=1 or 'Theano==0.7.0' not in template:
        raise ValueError('Expected the registered Theano 0.7/Python 2 CNN environment')
    encoded=base64.b64encode(FIXTURE_SCRIPT.read_bytes()).decode('ascii')
    return template+'\n'+COMPILER_INSTRUCTIONS+'ENV PYTHONUNBUFFERED=1\n'+(
        "RUN printf '%s' '"+encoded+"' | base64 -d > /tmp/pcv-cnn-fixture.py && python /tmp/pcv-cnn-fixture.py\n")
