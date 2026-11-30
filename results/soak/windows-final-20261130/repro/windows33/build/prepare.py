from pathlib import Path
import hashlib,json,subprocess,tarfile,posixpath,gzip,shutil
pin='3fdce1ddb9d44f0496484e509d740a6465beddcd';tree='846582446d311ead86d51066127ab95833c5f4a7';archive=Path('work/w176-build03/source.tar');expected='c4361633a1b846ddbf81ca6c9c272e68307c4602e48a77da3355ea3d17cf1d3c';work=Path('work/w176-build03');out=Path('outputs/w176-composition/build')
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for c in iter(lambda:f.read(1024*1024),b''):h.update(c)
 return h.hexdigest()
provided=Path('/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/windows-500file-fix-20261130/implementation/source-3fdce1ddb9d4.tar.gz')
provided_sha='e3a999b451c634c40c010634bbf86867a438c8bbcce4210a1ab34dee37e43b3d'
assert digest(provided)==provided_sha
with gzip.open(provided,'rb') as inp,archive.open('wb') as out_raw:shutil.copyfileobj(inp,out_raw,1024*1024)
assert digest(archive)==expected
with archive.open('rb') as f:assert subprocess.check_output(['git','get-tar-commit-id'],stdin=f,text=True).strip()==pin
# Verify every archive blob/mode by reconstructing its exact Git tree locally.
# The final integration object need not be imported into this older isolated clone.
tracked={};nodes={}
with tarfile.open(archive,'r:') as t:
 for m in t:
  n=m.name;assert not n.startswith('/') and '..' not in n.split('/'),n
  if m.isdir():continue
  assert m.isfile() or m.issym(),n
  data=m.linkname.encode() if m.issym() else t.extractfile(m).read()
  mode='120000' if m.issym() else ('100755' if m.mode&0o111 else '100644')
  sha=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
  assert n not in tracked,n;tracked[n]={'mode':mode,'git_blob':sha}
  current=nodes;parts=n.split('/')
  for part in parts[:-1]:current=current.setdefault(part,{})
  current[parts[-1]]=(mode,bytes.fromhex(sha))
def git_tree(node):
 body=b''
 for name,value in sorted(node.items(),key=lambda kv:kv[0].encode()+(b'/' if isinstance(kv[1],dict) else b'')):
  mode,sha=('40000',git_tree(value)) if isinstance(value,dict) else value
  body+=mode.encode()+b' '+name.encode()+b'\0'+sha
 return hashlib.sha1(b'tree '+str(len(body)).encode()+b'\0'+body).digest()
assert git_tree(nodes).hex()==tree,git_tree(nodes).hex()
manifest={};links={};makefile=None
with tarfile.open(archive,'r:') as t:
 for m in t:
  n=m.name;assert not n.startswith('/') and '..' not in n.split('/'),n
  if m.isdir():continue
  assert n in tracked,n
  if m.issym():
   target=posixpath.normpath(posixpath.join(posixpath.dirname(n),m.linkname));assert not m.linkname.startswith('/') and target!='..' and not target.startswith('../'),n
   data=m.linkname.encode();assert tracked[n]['mode']=='120000';links[n]=m.linkname
  else:
   assert m.isfile(),(n,m.type);data=t.extractfile(m).read();manifest[n]={'sha256':hashlib.sha256(data).hexdigest(),'size':len(data),'mode':m.mode}
   if n=='Makefile':makefile=data.decode()
  assert hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()==tracked[n]['git_blob'],n
assert set(manifest)|set(links)==set(tracked),(len(manifest),len(links),len(tracked))
transport=work/'source.tar.gz'
shutil.copyfile(provided,transport)
(work/'source-manifest.json').write_text(json.dumps({'regular_files':manifest,'symlinks':links},sort_keys=True)+'\n')
(out/'archive-verification.json').write_text(json.dumps({'provided_archive':str(provided),'provided_archive_sha256':provided_sha,'source':pin,'tree':tree,'archive':str(archive),'archive_sha256':expected,'archive_bytes':archive.stat().st_size,'git_archive_commit_header_verified':True,'all_git_blobs_verified':True,'verification_method':'all archive blobs/modes reconstructed to independently supplied exact Git tree','tracked_files':len(tracked),'regular_files':len(manifest),'symlinks':len(links),'transport_gzip_sha256':digest(transport),'transport_gzip_bytes':transport.stat().st_size},indent=2)+'\n')
(out/'frozen-Makefile.txt').write_text(makefile);print(json.dumps({'tracked':len(tracked),'regular':len(manifest),'symlinks':len(links),'compressed_bytes':transport.stat().st_size,'compressed_sha256':digest(transport)}))
