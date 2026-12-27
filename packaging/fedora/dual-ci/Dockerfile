FROM quay.io/fedora/fedora:rawhide
ARG BUILDER_UID
RUN dnf -y install mock mock-core-configs distribution-gpg-keys dnf5-plugins rpm-build \
        rpmlint fedora-license-data cpio diffutils shadow-utils sudo iproute util-linux \
        alsa-lib createrepo_c findutils python3 coreutils grep && dnf clean all \
    && useradd --create-home --groups mock --uid "$BUILDER_UID" builder \
    && echo 'builder ALL=(root) NOPASSWD: /usr/libexec/mock/mock' > /etc/sudoers.d/mock-builder \
    && chmod 0440 /etc/sudoers.d/mock-builder
WORKDIR /work
