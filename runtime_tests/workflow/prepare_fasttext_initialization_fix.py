"""Export a narrow upstream-source patch without editing the candidate clone."""
import difflib
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT.parent / 'runtime_tests/repos/fastText/src/densematrix.cc'
EXPECTED_SHA256 = '00ac62bc2c8cf8828099d2160bc565b5106466afbe093d0d3348e0b88f944114'
TARGET = ROOT / 'runtime_tests/docker/fasttext-init-fixed/initialization.patch'

OLD = '''  if (thread > 1) {
    std::vector<std::thread> threads;
    for (int i = 0; i < thread; i++) {
      threads.push_back(std::thread([=]() { uniformThread(a, i, seed); }));
    }
    for (int32_t i = 0; i < threads.size(); i++) {
      threads[i].join();
    }
  } else {
    // webassembly can't instantiate `std::thread`
    uniformThread(a, 0, seed);
  }'''

NEW = '''  // Keep the original ten RNG blocks, but assign all blocks to workers.
  const unsigned int blocks = 10;
  const unsigned int workers = thread == 0 ? 1 : std::min(thread, blocks);
  if (workers > 1) {
    std::vector<std::thread> threads;
    for (unsigned int worker = 0; worker < workers; worker++) {
      threads.push_back(std::thread([=]() {
        for (unsigned int block = worker; block < blocks; block += workers) {
          uniformThread(a, block, seed);
        }
      }));
    }
    for (auto& worker : threads) {
      worker.join();
    }
  } else {
    // WebAssembly can use the same complete initialization without threads.
    for (unsigned int block = 0; block < blocks; block++) {
      uniformThread(a, block, seed);
    }
  }'''


def main():
    raw = SOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise RuntimeError('Source changed; review this patch against the new source first')
    original = raw.decode('utf-8')
    source = original.replace('\r\n', '\n')
    if source.count(OLD) != 1:
        raise RuntimeError('Expected initialization function was not found exactly once')
    fixed = source.replace('#include <random>', '#include <algorithm>\n#include <random>', 1)
    fixed = fixed.replace(
        '  for (int64_t i = blockSize * block;\n       i < (m_ * n_) && i < blockSize * (block + 1);',
        '  const int64_t end = block == 9 ? m_ * n_ : blockSize * (block + 1);\n'
        '  for (int64_t i = blockSize * block;\n       i < end;', 1)
    fixed = fixed.replace(OLD, NEW, 1)
    if '\r\n' in original:
        fixed = fixed.replace('\n', '\r\n')
    patch = ''.join(difflib.unified_diff(original.splitlines(True), fixed.splitlines(True),
                                       fromfile='a/src/densematrix.cc', tofile='b/src/densematrix.cc'))
    if TARGET.exists() and TARGET.read_bytes() != patch.encode('utf-8'):
        raise RuntimeError('A different patch already exists; do not overwrite it')
    TARGET.write_text(patch, encoding='utf-8', newline='')
    print(f'Patch: {TARGET}\nOriginal source unchanged: {EXPECTED_SHA256}')


if __name__ == '__main__':
    main()
