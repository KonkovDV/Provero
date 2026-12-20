"""Optional AI module of Provero.Stroy, version 0.2, experimental.

A local embedding model proposes the estimate position for a KS-2 line whose rate code finds
nothing in the estimate: «--» instead of a code, a typo, a code from another base. The model
never decides money. Its proposals go into a separate file bound by SHA-256 to the estimate and
the acts; a person confirms each one; the checking core (`provero/`, Python standard library only)
uses only confirmed positions and checks price, volume and grade against them. A proposal nobody
confirmed changes neither the verdict nor any amount.

The module needs onnxruntime, tokenizers and numpy (`pip install -e .[ai]`) and the model files,
fetched once and checked against their SHA-256: `python -m provero_ai fetch`. After that it runs
without a network, on the customer's computer.
"""

__version__ = "0.2.0.dev0"
