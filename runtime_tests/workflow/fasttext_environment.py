"""Embed the verified initialization fix in reviewable Docker build instructions."""
import base64
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_SHA256 = '00ac62bc2c8cf8828099d2160bc565b5106466afbe093d0d3348e0b88f944114'
PATCH_SHA256 = '31440586887aab02b15459afe6650af843a02fed5d54282966dc12c094406f0c'
PATCH_PATH = ROOT / 'runtime_tests/docker/fasttext-init-fixed/initialization.patch'


def add_initialization_fix(dockerfile, repo):
    source = repo / 'src/densematrix.cc'
    if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError('The verified fastText initialization fix requires the recorded densematrix.cc version')
    patch = PATCH_PATH.read_bytes()
    if hashlib.sha256(patch).hexdigest() != PATCH_SHA256:
        raise ValueError('fastText initialization patch changed; review and test the new patch first')
    marker = 'RUN make -j2'
    if dockerfile.count(marker) != 1:
        raise ValueError('Expected one Make build step before inserting the initialization fix')
    encoded = base64.b64encode(patch).decode('ascii')
    instruction = (
        '# Verified source fix: initialize all matrix blocks and the final remainder.\n'
        'RUN printf \'%s  %s\\n\' ' + SOURCE_SHA256 + ' src/densematrix.cc | sha256sum -c - \\\n'
        "    && printf '%s' '" + encoded + "' | base64 -d > /tmp/pcv-init.patch \\\n"
        '    && patch --binary --batch --fuzz=0 -p1 < /tmp/pcv-init.patch\n')
    modified = dockerfile.replace(marker, instruction + marker, 1)
    change = dict(kind='compatibility', description=
        'Apply the tested fastText initialization source fix: fill all ten blocks and remaining elements before training. '
        'The original repository is unchanged; the patch is applied inside Docker. Patch SHA-256: ' + PATCH_SHA256)
    return modified, [change]
