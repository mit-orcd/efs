def case_admission_ready(snapshot):
    groups = snapshot.get('groups', [])
    return len(groups) == 2 and all(
        isinstance(group.get('workload', {}).get('stats', {}).get('pass'), int)
        and not isinstance(group['workload']['stats']['pass'], bool)
        and group['workload']['stats']['pass'] >= 20
        for group in groups
    )
