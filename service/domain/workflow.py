"""Bind catalog publication, live recommendations and downstream decisions."""
from . import availability, catalog, commitments, shortlist
from . import track_retrieval as rules


def configure(db):
    catalog.configure(db)
    availability.configure(db)
    shortlist.configure(db)
    commitments.configure(db)


def stage(db, data):
    return catalog.stage(db, data, rules.normalize)


def recommend(db, data):
    return shortlist.assemble(db, data, rules, commitments.occupied)


def issue(db, data):
    return commitments.issue(db, data, rules)


ACTIONS = {
    "stage-edition-tracks": stage,
    "publish-edition-tracks": catalog.activate,
    "catalog-history": catalog.overview,
    "post-track-takedown": availability.post,
    "notice-history": availability.history,
    "inspect-availability": availability.impact,
    "recall-edition-tracks": recommend,
    "inspect-offer": shortlist.inspect,
    "list-recent-offers": shortlist.recent,
    "issue-playout-clearance": issue,
    "inspect-playout-clearance": commitments.inspect,
    "withdraw-playout-clearance": commitments.withdraw,
    "list-occupied-resources": commitments.schedule,
    **rules.ACTIONS,
}
# Mutable recommendations and live decisions always recheck upstream state.
REPLAY_ACTIONS = set()
