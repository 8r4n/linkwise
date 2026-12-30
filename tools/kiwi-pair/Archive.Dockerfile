# Numerical reference runtime. Use only for isolated, trusted offline replay.
FROM ubuntu:20.04@sha256:8feb4d8ca5354def3d8fce243717141ce31e2c428701f6682bd2fafe15388214
COPY ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
RUN set -eux; \
    sed -i 's|http://|https://|g' /etc/apt/sources.list; \
    apt-get -o Acquire::Retries=3 update; \
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        python3=3.8.2-0ubuntu2 python3.8=3.8.10-0ubuntu1~20.04.18 \
        python3-numpy=1:1.17.4-5ubuntu3.1 python3-scipy=1.3.3-3build1 \
        libblas3=3.9.0-1build1 liblapack3=3.9.0-1build1 gcc libc6-dev libstdc++6 zlib1g make; \
    dpkg-query -W python3.8 python3-numpy python3-scipy libblas3 liblapack3; \
    python3 -c 'import sys, numpy, scipy; assert sys.version_info[:3] == (3,8,10) and (numpy.__version__, scipy.__version__) == ("1.17.4", "1.3.3")'; \
    rm -rf /var/lib/apt/lists/*
ENV PATH=/opt/rust/bin:/usr/bin:/bin
WORKDIR /src/tools/kiwi-pair
