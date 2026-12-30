// Test full coverage, remainder handling, and thread-independent RNG blocks.
#include "densematrix.h"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <limits>
#include <vector>

int main() {
  const float bound = 0.1f;
  const int seed = 42;  // One fixed input to compare the same RNG across workers.
  int failed = 0;
  int cases = 0;
  // Empty, smaller-than-ten, divisible-by-ten, and remainder matrices.
  for (int size : {0, 1, 7, 10, 11, 199, 200, 201}) {
    std::vector<float> reference;
    for (unsigned workers : {1u, 2u, 3u, 9u, 10u, 12u}) {
      fasttext::DenseMatrix matrix(size, 1);
      if (size > 0) {
        std::fill(matrix.data(), matrix.data() + size,
                  std::numeric_limits<float>::quiet_NaN());
      }
      matrix.uniform(bound, workers, seed);
      int finite = 0;
      bool within_bounds = true;
      bool equal_reference = true;
      for (int i = 0; i < size; i++) {
        const float value = matrix.data()[i];
        finite += std::isfinite(value);
        within_bounds &= std::isfinite(value) && value >= -bound && value <= bound;
        if (workers == 1) reference.push_back(value);
        else equal_reference &= value == reference[i];
      }
      const bool passed = finite == size && within_bounds && equal_reference;
      ++cases;
      failed += !passed;
      std::cout << "size=" << size << " workers=" << workers
                << " finite=" << finite << " same_values=" << equal_reference
                << " passed=" << passed << '\n';
    }
  }
  std::cout << "cases=" << cases << " failed=" << failed << '\n';
  return failed == 0 ? 0 : 1;
}
