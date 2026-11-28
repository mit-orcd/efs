import unittest
from frozen_files import FrozenTables
from readiness import Refused

class FrozenTableTests(unittest.TestCase):
 def test_only_frozen_threads_with_no_live_sharer_reuse(self):
  tasks={10:10,11:10,12:10,20:20,21:20}
  equal=lambda a,b:0 if {a,b}<={10,11,21} else 1
  self.assertEqual(FrozenTables(tasks,{10,11},equal).reuse,{}) # live21 shares
  plan=FrozenTables(tasks,{10,11,21},equal)
  self.assertEqual(plan.reuse,{11:10});plan.verify()
  self.assertNotIn(12,plan.reuse);self.assertNotIn(21,plan.reuse)
 def test_unsupported_or_error_never_means_shared(self):
  def error(a,b):raise PermissionError('no kcmp')
  self.assertEqual(FrozenTables({10:10,11:10},{10,11},error).reuse,{})
 def test_changed_relation_or_new_live_sharer_refuses(self):
  for shared_outside in (True,False):
   relation={(10,11):0,(10,20):1}
   plan=FrozenTables({10:10,11:10,20:20},{10,11},lambda a,b:relation[a,b])
   self.assertEqual(plan.reuse,{11:10})
   relation[(10,20) if shared_outside else (10,11)]=0 if shared_outside else 1
   with self.assertRaises(Refused):plan.verify()
if __name__=='__main__':unittest.main()
