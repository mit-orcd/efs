from pathlib import Path
from types import SimpleNamespace
import summarize,trace,tails,results
if not __debug__: raise RuntimeError('Assertions must be enabled')
paths=sorted(Path('rounds').iterdir())
for p in paths:
    summarize.analyze(SimpleNamespace(folder=p))
    trace.analyze(p)
    tails.tails(p)
results.generate(paths,Path('tables'))
