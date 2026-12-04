# Ubuntu Tenacious arm64 compatibility build

On 4 December 2026 the Ubuntu 27.04 development release pocket had no rmcp 3 binary. The proposed pocket carried the 3.10.0-1 source and macros but only the older 3.3.0-1 rmcp binary for arm64. Launchpad recorded a dependency wait on the 3.10 macros. A build with the three [Debian crate candidates](../debian-deps/) installed and every other Linkwise build dependency from the release pocket stopped at the four virtual packages for rmcp's default, macros, server and transport-io features. [Launchpad arm64 build 34063005](https://launchpad.net/ubuntu/+source/rust-rmcp/3.10.0-1/+build/34063005) · [Ubuntu migration status](https://ubuntu-archive-team.ubuntu.com/proposed-migration/update_excuses.html#rust-rmcp)

The proposed macros require darling 0.24. Combining them with the release's serde-with-macros requires two incompatible darling versions. Selecting their proposed replacements exposed incompatible jiff 1 and 0.2 dependencies through schemars and postgres-types. This bench overlay builds the 3.10 macros against release darling 0.23 and syn 2. Two call sites read the optional lifetime from a reference receiver using syn 2's representation. The rmcp library retains Ubuntu's source and quilt patches. The local versions of both packages sort below Ubuntu's official 3.10.0-1.

The rebuilt macro package passed its 20 unit tests. The installed libraries also passed Ubuntu’s unmodified upstream integration suites for prompt macros (8 tests) and tool macros (16 tests), including asynchronous borrowed-receiver examples.

## Build in a disposable Tenacious chroot

Use Tenacious release binary repositories and enable a `deb-src` entry for `tenacious-proposed` in universe. Leave proposed binary repositories disabled. Install `build-essential`, `dpkg-dev`, `patch` and the three Debian crate candidate binaries. The `debian-keyring` package supplies the maintainers’ keys for independent verification of both original source signatures. Run source preparation and builds as an ordinary user, and use root for APT.

```sh
work=$(mktemp -d)
packaging/ubuntu-deps/prepare.sh "$work"
cd "$work"
for package in rust-rmcp-macros rust-rmcp; do
    sudo apt-get build-dep "./$package-3.10.0"
    (cd "$package-3.10.0" && dpkg-buildpackage -us -uc -sa)
    sudo apt-get install "./lib${package}-dev_3.10.0-1~linkwiseubuntu1_$(dpkg --print-architecture).deb"
done
```

The helper verifies both Ubuntu source control files and their four companion tarballs against the pinned SHA-256 digests. For an offline source preparation, pass the directory containing those six original files as its second argument.

Use the Linkwise `.dsc` with its companion tarballs to build and test the application in the same chroot.

```sh
sudo apt-get build-dep /path/to/linkwise_VERSION.dsc
dpkg-source -x /path/to/linkwise_VERSION.dsc linkwise-build
(cd linkwise-build && dpkg-buildpackage -b -us -uc)
```

The native arm64 Linkwise build passed 178 tests, with 21 optional tests ignored. The Ubuntu minimal container image excludes installed man pages by default. Its first installed-package test passed the CLI checks and stopped when checking for the manuals. Reinstalling the identical binary with Linkwise documentation included produced a complete `modem PASS` as an unprivileged user. To repeat the check in a disposable Ubuntu minimal testbed, enable these package files before installing the binary.

```sh
sudo tee /etc/dpkg/dpkg.cfg.d/zz-linkwise-documentation >/dev/null <<'EOF'
path-include=/usr/share/man/man1/linkwise.1.gz
path-include=/usr/share/man/man5/linkwise-station.5.gz
path-include=/usr/share/man/man8/linkwise-modemd.8.gz
path-include=/usr/share/doc/linkwise-modem/*
EOF
sudo apt-get install ./linkwise-modem_VERSION_arm64.deb
sudo dpkg -V linkwise-modem
sudo autopkgtest -B /path/to/linkwise_VERSION.dsc -- null
```

Ubuntu archive inclusion still depends on the official rmcp build and migration, along with publication of the Debian crate dependencies. The local packages provide a way to verify compatibility during that transition.
