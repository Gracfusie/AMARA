# Third-party benchmark data

The source code license for this repository does not automatically cover files
under `app/`. Preserve the attribution embedded in benchmark files and confirm
the exact redistribution terms before changing the repository visibility.

## GSet (`app/Gset`)

Yinyu Ye’s archive distributes the original G-numbered edge lists. The artifact contains G1–G67, G70, G72, G77 and G81. SuiteSparse lists G1–G67 as matrices and licenses its collection matrices under CC BY 4.0. Cite Ye and the collection (Davis and Hu, 2011), retain the attribution and identify changes to a collection matrix. The Stanford index also supplies the four higher-numbered instances. Its index gives no redistribution terms for those files, and the collection's license does not establish terms for Stanford's original edge-list files. [Original edge lists](https://web.stanford.edu/~yyye/yyye/Gset/) · [SuiteSparse Gset group](https://sparse.tamu.edu/Gset) · [Collection license and citations](https://sparse.tamu.edu/about)

## Middlebury Barn2 (`app/mrf_sm`)

The Barn2 stereo images originate from the Middlebury 2001 stereo dataset.
Middlebury grants permission to use and publish the images and disparity maps
and requests citation of the corresponding dataset paper. For Barn2 and the resized copies, cite D. Scharstein and R. Szeliski, “A Taxonomy and Evaluation of Dense Two-Frame Stereo Correspondence Algorithms,” IJCV 47, 7–42 (2002):

- https://vision.middlebury.edu/stereo/data/

## SATLIB (`app/3sat`)

The `uf*` instances correspond to SATLIB uniform random 3-SAT benchmarks.
SATLIB asks research users to acknowledge:

Holger H. Hoos and Thomas Stutzle, "SATLIB: An Online Resource for Research on
SAT," SAT 2000, pp. 283-292.

The SATLIB pages provide downloads and citation instructions but do not state a
software-style redistribution license. Confirm the intended redistribution
terms before public release:

- https://www.cs.ubc.ca/~hoos/SATLIB/

## DIMACS/COLOR instances (`app/COLOR`)

These graph-coloring instances are distributed by the CMU/DIMACS benchmark
collection. Their in-file `SOURCE` records are third-party attribution and must
not be removed. The collection page documents provenance and provides the
benchmark downloads, but it does not state a repository-wide license:

- https://mat.tepper.cmu.edu/COLOR/instances.html

The files `cora.col`, `citeseer.col` and `pubmed_graph.col` have a different source. Their headers identify PyTorch Geometric, and their vertex and edge counts match its Planetoid citation networks. Here they are stored as coloring edge lists. The loader documentation gives provenance but does not specify redistribution rights for the underlying data. [Planetoid datasets](https://pytorch-geometric.readthedocs.io/en/latest/generated/torch_geometric.datasets.Planetoid.html)

## Pegasus and Zephyr (`app/dwave_topology`)

The topology generator calls D-Wave NetworkX. Its example outputs are in `app/dwave_topology/out/`; the ten experiment edge lists are in `app/inputs/scheduling/topologies.zip`. These are generated topology graphs. D-Wave distributes the generator library under Apache 2.0. [D-Wave NetworkX](https://pypi.org/project/dwave-networkx/)

## Bayesian networks (`app/bn`)

These BIF networks were collected from the bnlearn Bayesian Network Repository,
which in turn records multiple original sources. The bnlearn web pages are CC
BY-SA, but individual network provenance may differ. Confirm the applicable
terms for each redistributed network and retain its source citation:

- https://www.bnlearn.com/bnrepository/

## RTL and comparison workloads

The CV32E40P source bundle includes its upstream license. 
The AIA capture uses the KU Leuven MICAS AIA RTL. The bundled modified testbench and four RTL compatibility files derive from that project. Its Apache 2.0 license accompanies them as `AIA-LICENSE`. The modifications make clock generation, image loading, startup, and event collection work in Verilator. [CV32E40P](https://github.com/openhwgroup/cv32e40p) · [AIA](https://github.com/KULeuven-MICAS/aia_chip) · 
