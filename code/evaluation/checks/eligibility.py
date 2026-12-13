from evaluation.data import pair


def check(case):
    errors = []
    for item in case.row["allocations_json"]:
        ad, scope = pair(item)
        a, s = case.data.ads.get(ad), case.data.scopes.get(scope)
        if not a or a["ad_source"] != "campaign" or a["campaign_id"] != case.request["campaign_id"]:
            errors.append(f"{ad} is not a client ad of this campaign")
        if not s or s["case_id"] != case.case_id or s["eligible"] != 1:
            errors.append(f"{scope} is not an eligible scope of this case")
    return errors
