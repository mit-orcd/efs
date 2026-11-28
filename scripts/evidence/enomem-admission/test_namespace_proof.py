import unittest
from namespace_proof import *
from readiness import Refused
class AliasTests(unittest.TestCase):
 def test_ancestor_mount_alias_and_subtree_bind(self):
  own=mounts('1 0 8:1 / / rw - ext4 /dev/vda rw\n2 1 8:2 / /data rw - ext4 /dev/vdb rw\n')
  device,path=owner_location('/data/efs/job',own)
  view=mounts('3 0 8:2 / /elsewhere rw - ext4 /dev/vdb rw\n4 3 8:2 /efs/job/stores /bind rw - ext4 /dev/vdb rw\n')
  aliases,held=project_aliases(device,path,view)
  self.assertIn('/elsewhere/efs/job',aliases);self.assertEqual(held,[4])
  self.assertTrue(refers_to_owner('/elsewhere/efs/job/file (deleted)',aliases))
  self.assertFalse(refers_to_owner('/elsewhere/efs/job-other/file',aliases))
 def test_component_match_preserves_posix_path_semantics(self):
  names=['','.', '..', '/', '//', '/a', '/a/', '/a/.', '/a//b', '/a/b', '/a/../b', '/ab', 'a/b', '/a/b (deleted)', '/a/b (deleted) (deleted)']
  for alias in names:
   for target in names:
    path=PurePosixPath(target.removesuffix(' (deleted)'));parent=PurePosixPath(alias)
    with self.subTest(alias=alias,target=target):
     self.assertEqual(refers_to_owner(target,[alias]),path==parent or path.is_relative_to(parent))
 def test_fuse_mount_below_alias_is_retained(self):
  own=mounts('1 0 8:1 / / rw - ext4 /dev/vda rw\n');device,path=owner_location('/owner/job',own)
  view=mounts('2 0 8:1 / /other rw - ext4 /dev/vda rw\n3 2 0:9 / /other/owner/job/mount1 rw - fuse.efs efs rw\n')
  self.assertEqual(project_aliases(device,path,view)[1],[3])
 def test_owner_root_mount_and_malformed_table_refused(self):
  with self.assertRaises(Refused):owner_location('/owner',mounts('1 0 8:1 / /owner rw - ext4 disk rw\n'))
  with self.assertRaises(Refused):mounts('broken')
if __name__=='__main__':unittest.main()
