"""Complete campaign state machine, with no activation entry point.

All host effects go through one owner-bound driver. Tests use a local deterministic
fixture driver; Linux deployment requires independent qualification and admission.
No retry of a failed build/workload, no lazy unmount, and no payload deletion.
"""
import copy, time
from containment import grant_check, lease_check
from readiness import check
from campaign_contract import ROLES, COMPONENTS, digest, validate_runtime


class Campaign:
    """One build, three nodes, two clients, one bounded workload, one retirement.

    Driver methods perform bounded operations and must never spawn unmanaged
    children. Grant acquisition is atomic or the driver must roll it back.
    The final result preserves every failure; cleanup cannot turn failure to PASS.
    """
    def __init__(self,plan,grant,driver,clock=time.monotonic,wall=time.time,sleep=time.sleep):
        self.plan=copy.deepcopy(plan);self.grant=copy.deepcopy(grant);self.driver=driver
        self.clock=clock;self.wall=wall;self.sleep=sleep;self.runtime=None
        self.nonce=grant.get('nonce');self.grant_digest=None;self.claimed=False
        self.children={};self.mounted={};self.errors=[];self.events=[]
        self.started=clock();self.deadline=self.started+1200
    def admission_guard(self):
        check(self.clock()<self.deadline,'campaign deadline')
        lease_check(self.driver.lease(),self.nonce,self.grant_digest,self.wall())
    def guard(self):
        self.admission_guard()
        self.driver.owner_check()
        validate_runtime(self.driver.runtime(),self.nonce,self.runtime)
        self.driver.verify_hierarchy()
        usage=self.driver.accounting()
        check(type(usage) is dict and set(usage)==set(COMPONENTS),'all input/build components required')
        check(all(type(v) is int and v>=0 for v in usage.values()) and sum(usage.values())<=6*1024**3,'aggregate allocation')
        check(self.driver.inventory_safe() is True,'incomplete or foreign inventory: '+str(getattr(self.driver,'inventory_failure',{})))
    def spawn(self,role,args):
        self.guard();self.admission_guard();check(role not in self.children,'duplicate child role')
        self.children[role]=self.driver.spawn(role,list(args),dict(self.plan['environment']))
        self.events.append('start '+role)
    def alive(self):
        for role in ROLES:
            if role in self.children:check(self.driver.poll(self.children[role]) is None,role+' exited')
    def wait_exit(self,role,bound):
        end=min(self.deadline,self.clock()+bound)
        while True:
            self.guard()
            if role=='workload':self.alive()
            rc=self.driver.poll(self.children[role])
            if rc is not None:
                check(type(rc) is int and rc==0,role+' exit failure');return
            check(self.clock()<end,role+' deadline');self.sleep(2)
    def ready(self,role):
        end=min(self.deadline,self.clock()+30)
        while True:
            self.guard();self.alive()
            observation=self.driver.ready(role)
            if observation is not None:
                if role.startswith('client'):
                    i=int(role[-1])-1
                    check(type(observation) is dict and observation.get('path')==self.plan['mounts'][i] and
                          type(observation.get('mount_id')) is int and observation['mount_id']>0 and
                          observation.get('producer')==self.driver.identity(self.children[role]),'mount producer identity')
                    check(observation['mount_id'] not in [x['mount_id'] for x in self.mounted.values()],'duplicate mount')
                    self.mounted[role]=observation
                else:check(observation is True,'node not ready')
                return
            check(self.clock()<end,role+' startup deadline');self.sleep(.05)
    def run(self):
        result={'nonce':self.nonce,'runtime_identity':None,'verdict':'NOTRUN','closure':False,'payload_pruned':False,'events':self.events,'errors':self.errors}
        try:
            expected={'plan_digest':digest(self.plan),'inputs_digest':self.driver.input_identity()}
            self.grant_digest=grant_check(self.grant,expected,self.wall())
            self.driver.preflight(self.plan,self.grant)
            # Preflight may consume the admission window. Recheck before ownership writes.
            grant_check(self.grant,expected,self.wall());self.admission_guard()
            self.driver.claim(self.nonce,self.grant_digest);self.claimed=True
            self.runtime=validate_runtime(self.driver.runtime(),self.nonce)
            result['runtime_identity']=copy.deepcopy(self.runtime)
            self.admission_guard()
            self.driver.create_hierarchy()
            self.guard();self.driver.prepare_build()
            self.spawn('build',self.plan['build']);self.wait_exit('build',1200)
            self.guard();self.driver.verify_build()
            for role in ('node1','node2','node3'):
                self.spawn(role,self.plan['nodes'][role]);self.ready(role)
            cluster_deadline=min(self.deadline,self.clock()+30)
            while True:
                self.guard();self.alive()
                if self.driver.verify_cluster() is True:break
                check(self.clock()<cluster_deadline,'cluster readiness deadline')
                self.sleep(.1)  # read-only readiness; never repeats a workload
            for role in ('client1','client2'):
                self.spawn(role,self.plan['clients'][role]);self.ready(role)
            self.spawn('workload',self.plan['workload']);self.wait_exit('workload',240)
            check(self.driver.workload_result() is True,'workload semantic failure')
            result['verdict']='PASS'
        except BaseException as error:
            self.errors.append(str(error));result['verdict']='FAIL' if self.claimed else 'NOTRUN'
        finally:
            result['workload_verdict']=result['verdict']
            if self.claimed:self.retire(result)
            else:
                try:self.driver.close_preflight()
                except BaseException as error:self.errors.append('preflight handles: '+str(error))
        return result
    def retire(self,result):
        """Cleanup ignores revoked *write* lease but never ignores owner identity.
        Nodes remain alive while clients normally unmount and export captures.
        Partial client starts are included: a mount can appear before ready().
        """
        def attempt(label,fn):
            try:self.driver.owner_check();return fn()
            except BaseException as error:
                self.errors.append(label+': '+str(error));result['verdict']='FAIL';return None
        end=self.clock()+45
        attempt('stop workload',lambda:self.driver.stop_roles(['workload','build'],end))
        unmounted=True
        for role in ('client2','client1'):
            if role not in self.children:continue
            i=int(role[-1])-1
            ok=attempt('normal unmount '+role,lambda r=role,n=i:self.driver.normal_unmount(
                r,self.plan['mounts'][n],self.mounted.get(r),self.plan['normal_unmount'][n],end))
            unmounted = (ok is True) and unmounted
        if not unmounted:result['verdict']='FAIL'
        # Export is assessed after both client loops have ended, before node stop.
        if len([r for r in self.children if r.startswith('client')])==2 and unmounted:
            ok=attempt('capture',lambda:self.driver.collect_captures(self.children))
            if ok is not True:result['verdict']='FAIL'
        attempt('stop owner descendants',lambda:self.driver.stop_all(end))
        proof=attempt('retirement',lambda:self.driver.retirement(self.runtime))
        result['retirement']=proof
        if type(proof) is dict and set(proof)=={'pending_outer','descendants_stopped'} and proof=={'pending_outer':True,'descendants_stopped':True}:
            if not self.errors and result['workload_verdict']=='PASS':result['verdict']='PENDING_OUTER_RETIREMENT'
            # This is never a final acceptance receipt. Outer parent must verify
            # its exited unit and global reference absence before acceptance.
            return
        result['verdict']='CLEANUP_BLOCKED'
