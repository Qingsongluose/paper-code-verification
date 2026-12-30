The bundle contains the single deliberate fault commit on top of the catalog's pinned GloVe revision. After restoring the seven checkouts, run these commands from this project's root with a new destination directory:

```powershell
git clone --no-hardlinks ../runtime_tests/repos/GloVe ../runtime_tests/repos/GloVe-fault
$bundle = (Resolve-Path examples/glove-fault/fault.bundle).Path
git -C ../runtime_tests/repos/GloVe-fault fetch $bundle HEAD
git -C ../runtime_tests/repos/GloVe-fault checkout --detach FETCH_HEAD
```

Expected HEAD: bfa23d1c7fa8ce9f3cf5d7dd7d70ed34cd29cb01.
