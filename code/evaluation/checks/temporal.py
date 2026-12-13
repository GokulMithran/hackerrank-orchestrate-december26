from evaluation.data import source_ids, visible


def check(case):
    return [f"{source}: evidence available after {case.cutoff}"
            for source in sorted(source_ids(case.row))
            if any(not visible(record, case.cutoff) for _, record in case.data.sources.get(source, []))]
