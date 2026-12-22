# Data and third-party notices

The [MIT license](LICENSE) covers original Greatsage software and accompanying documentation. Upstream libraries, publications and datasets retain their own licenses. The NucZ-Tec name and logo identify this project. No trademark rights or endorsement are implied.

## Computed examples

- The Open-21 archive in `fusion-diagnostics/native/Resources/` uses 21 parameter sets from [prepare_open21.py](fusion-diagnostics/native/prepare_open21.py). The public build generates analytic walls, illustrative coils and three synthetic sensor rings per model. Machine names label scenarios. No surveyed CAD, paper digitizations, facility sensor coordinates or experimental waveforms are included in this catalog. Regenerate it without arguments. The optional external loader requires matching geometry files and a trusted local limiter pickle. Never unpickle an untrusted file.
- [T1](data/t1/README.md) and [D6](data/d6/README.md) are synthetic archives. The early T1 export, later T1 series in the app, first-frame equilibria and D6 layouts have different provenance and solver status. See [field checks](fusion-diagnostics/native/FieldCheck.md), [geometry checks](fusion-diagnostics/native/D6Audit.md) and the [D6 experiment](experiments/Greatsage-D6-joint/README.md). Original upstream solver inputs for these archives are separate. Replay uses the supplied outputs.
- The MAST-U-like example libraries and T1 static examples use results produced with [FreeGSNKE](https://github.com/FusionComputingLab/freegsnke) 3.1.1. Its source is a separate dependency for regenerating selected examples. See [input hashes](fusion-diagnostics/inputs.sha256) and [library builder](fusion-diagnostics/build_library.py).

## Experimental data

[UK Atomic Energy Authority, FAIR-MAST Level 2](https://ukaea.github.io/fair-mast/level2-data.html) is licensed under [Creative Commons Attribution-ShareAlike 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/). This license applies to the processed subset and adaptations of that data, separately from the software. Retain attribution and indicate changes when sharing.

The project selected shots 17616, 17703, 17782, 17810, 17836, 17985, 18031 and 30421, extracted diagnostic and equilibrium arrays, and converted Zarr subsets into NumPy archives. See the [extraction script](great-sage/tools/extract_mast_v3.py) and [index](great-sage/examples/data/mast_real/index.json). The same terms apply to adapted data shown in the MAST reports and figures under `great-sage/outputs/`, including app previews and embedded viewer payloads. Analysis, fits and predictions were performed by the Greatsage project.

## Background reading

- [Svensson et al., Connecting physics models and diagnostic data using Bayesian graphical models](https://scipub.euro-fusion.org/wp-content/uploads/2014/11/EFDC100617.pdf).
- [Kwak et al., Bayesian modelling of multiple plasma diagnostics at Wendelstein 7-X](https://doi.org/10.1088/1741-4326/ad6e02).
- [Research notes and additional references](great-sage/docs/references/minerva_framework_notes.md).

Greatsage is an independent implementation. This repository contains no MINERVA executable, source distribution or local copies of the research papers.
