#!/usr/bin/env python3
"""Local plan review or supervisor entry inside an independently admitted unit.

No activation/systemd-run/SSH command is executed here. --owned-unit refuses
unless a fresh exact grant and the existing Linux owner unit both validate.
Global inventory is fail-closed; historical qualification does not admit this run.
"""
import argparse,json,os,signal,sys
from pathlib import Path
from campaign import Campaign
from campaign_contract import build_plan,build_peer_plan,unit_argv
from linux_campaign import LinuxCampaignDriver,read_json
from readiness import check,readiness


def review(manifest):
    check(type(manifest) is dict and set(manifest)=={'plan','grant','inputs'},'campaign manifest schema')
    p=manifest['plan']
    factory=build_peer_plan if manifest['inputs'].get('qualification_trace',{}).get('campaign_mode')=='peer-fixture' else build_plan
    check(p==factory(p['root'],p['ports'],p['tools']),'plan differs from fixed campaign')
    check(type(manifest['inputs']) is dict,'input manifest')
    return {'plan':p,'activation_command':unit_argv(p,manifest['grant']['nonce'],str(Path(p['root'])/'input/manifest.json')),
            'execution_enabled':False,'qualification':readiness()}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--review',type=Path);mode.add_argument('--owned-unit',type=Path)
    args=parser.parse_args(argv);path=args.review or args.owned_unit
    manifest=read_json(path,1024*1024);summary=review(manifest)
    if args.review:
        print(json.dumps(summary,indent=2));return 0
    check(sys.platform=='linux','owned unit requires Linux')
    plan=manifest['plan'];grant=manifest['grant']
    check(path==Path(plan['root'])/'input/manifest.json','manifest outside owned input')
    driver=LinuxCampaignDriver(plan,grant['nonce'],manifest['inputs'])
    previous={}
    def interrupt(signum,frame):driver.interrupted=True
    try:
        for signum in (signal.SIGTERM,signal.SIGINT):
            previous[signum]=signal.signal(signum,interrupt)
        result=Campaign(plan,grant,driver).run()
        # Records failures even when preflight refused; stdout is retained by the
        # outer parent, whose unit log is part of its allocation/evidence budget.
        print(json.dumps(result,sort_keys=True),flush=True)
        return 0 if result['verdict'] in ('PASS','PENDING_OUTER_RETIREMENT') else 1
    finally:
        for signum,handler in previous.items():signal.signal(signum,handler)

if __name__=='__main__':raise SystemExit(main())
