# Linkwise Debian and Ubuntu review source

The [unsigned source control file](linkwise_0.1.0~git20261204.fdccaf5-3.dsc), [upstream source](linkwise_0.1.0~git20261204.fdccaf5.orig.tar.gz) and [Debian packaging](linkwise_0.1.0~git20261204.fdccaf5-3.debian.tar.xz) form the complete quilt source package, revision 3. Download all three alongside [SHA256SUMS](SHA256SUMS). In a Debian or Ubuntu build environment, run these from the download directory.

```sh
sha256sum --check SHA256SUMS
dpkg-source -x 'linkwise_0.1.0~git20261204.fdccaf5-3.dsc' linkwise-source
```

This package targets `UNRELEASED`. It is available for technical review. The source is unsigned, and neither Debian nor Ubuntu has received an upload. The [packaging review](https://github.com/8r4n/linkwise/pull/40) tracks the builds, installed tests and remaining archive dependencies. The [three Debian crate recipes](https://github.com/8r4n/linkwise/tree/14e193d3b0b05a30089eae73823ded2642bc833b/packaging/debian-deps) explain how to reproduce the build while those packages are outside the archive.

Revision 3 requires the distribution to supply serde_json 1.0.157 or newer. Earlier Ubuntu revision 2 builds used an affected release and are superseded.
