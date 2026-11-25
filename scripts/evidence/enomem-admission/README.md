# ENOMEM admission capture controls

Diagnostic preparation only. `discriminator.py` transforms a private source
copy and classifies bounded terminal records. `capture.h` binds a preopened
capture descriptor to independently supplied producer identity; `terminal.h`
records failure-only admission events without operation-path I/O.

Local checks:

```sh
python3 scripts/evidence/enomem-admission/test_discriminator.py
python3 scripts/evidence/enomem-admission/test_capture.py
```

These controls do not provide a launcher, resource containment, a qualified
Linux build, mounted capture, or natural ENOMEM reproduction. The caller must
prove worker join before capture completion. Unfinished launcher/backend work
remains separate and OPEN. No soak restart is authorized.
