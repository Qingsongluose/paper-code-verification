# Use the exact failed-trial image as the base; do not install new dependencies.
ARG BASE_IMAGE=capstone-pi-catalog-fasttext:trial
FROM ${BASE_IMAGE}
COPY initialization.patch /opt/pcv-initialization.patch
RUN printf '%s  %s\n' 00ac62bc2c8cf8828099d2160bc565b5106466afbe093d0d3348e0b88f944114 src/densematrix.cc | sha256sum -c - \
    && patch --binary --batch --fuzz=0 -p1 < /opt/pcv-initialization.patch \
    && make -j2
