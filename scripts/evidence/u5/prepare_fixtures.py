#!/usr/bin/env python3
"""Recreate U5's tiny Linux baseline/mutant fixtures from immutable Git sources.

Usage: python3 scripts/evidence/u5/prepare_fixtures.py NEW_OUTPUT_DIRECTORY
No captured logs or runtime stores are inputs. Never overwrite old evidence.
"""
import hashlib,json,subprocess,sys
from pathlib import Path

BASE='00d306feaf35400913ce9c24749470b11b858164'
SOURCE='f49815c392c6b4bc8a9a08a9a30de4b91e502e54'
ROOT=Path(__file__).resolve().parents[3]

def source(ref,path):
    return subprocess.check_output(['git','show',ref+':'+path],cwd=ROOT).decode()

def replace_once(text,old,new):
    assert text.count(old)==1,(old,text.count(old))
    return text.replace(old,new,1)

def main():
    out=Path(sys.argv[1]);out.mkdir(parents=True,exist_ok=False)
    current=source(SOURCE,'tests/live/append_failover.py')
    variants={
        'baseline':source(BASE,'tests/live/append_failover.py'),
        'retain-descriptor':replace_once(current,"            os.close(fd)\n        except OSError as e:\n            errors.append(f'close before","            pass  # mutant: retain writer ownership\n        except OSError as e:\n            errors.append(f'close before"),
        'skip-final-fsync':replace_once(current,'        os.fsync(fd)\n    except OSError as e:\n        fsync_rc','        pass  # mutant: omit final durability call\n    except OSError as e:\n        fsync_rc'),
        'hide-final-error':replace_once(current,'        fsync_rc = e.errno','        fsync_rc = 0  # mutant: hide failure'),
        'availability-pass':replace_once(current,"    return (accounting['accounted_failures'] == 0 and\n            sum(r['error_count'] for r in results) == accounting['failed_writes'])",'    return True  # mutant: excuse application errors'),
        'hide-final-close':replace_once(current,"            errors.append(f'close errno={e.errno}')",'            pass  # mutant: hide final close error'),
    }
    hashes={}
    for name,text in variants.items():
        p=out/(name+'.py');compile(text,str(p),'exec');p.write_text(text)
        hashes[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
    for name in ('test_append_failover_settle.py','test_append_failover_accounting.py'):
        p=out/name;p.write_text(source(SOURCE,'tests/'+name));hashes[name]=hashlib.sha256(p.read_bytes()).hexdigest()
    (out/'source-hashes.json').write_text(json.dumps(dict(base=BASE,candidate=SOURCE,hashes=hashes),indent=2)+'\n')

if __name__=='__main__':
    main()
