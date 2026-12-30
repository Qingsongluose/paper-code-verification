#include "densematrix.h"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <limits>

int main() {
  for (unsigned threads : {1u, 10u}) {
    fasttext::DenseMatrix matrix(20, 10);
    // Sentinel makes untouched elements observable instead of relying on heap contents.
    std::fill(matrix.data(), matrix.data() + 200, std::numeric_limits<float>::quiet_NaN());
    matrix.uniform(0.1f, threads, 42);
    int finite = 0;
    for (int i = 0; i < 200; ++i) finite += std::isfinite(matrix.data()[i]);
    std::cout << "threads=" << threads << " finite=" << finite << " total=200\n";
  }
}
