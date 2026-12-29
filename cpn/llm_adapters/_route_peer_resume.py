"""Private same-run route group derived from the original exact resume check."""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping


_ROUTE_FIELDS = ("route_id", "provider", "backend", "protocol", "transport", "outbound_model")


def _audit_identity(value):
    if not isinstance(value, Mapping):
        return None
    identity = tuple(value.get(key) for key in _ROUTE_FIELDS)
    if any(type(item) is not str or not item or item != item.strip() for item in identity):
        return None
    return identity


@dataclass(frozen=True, repr=False)
class _VerifiedResumePeers:
    own: tuple[str, ...]
    members: tuple[tuple[str, ...], ...]
    expected_policy: dict


def _verified_peer_profiles(rows):
    """Each row is one stock-verified transition: profile, model, exact policy.

    A None policy denotes a same-model writer outside the qualified private
    external singleton set. Validate only these in-memory prior observations.
    """
    grouped = {}
    profile_models = {}
    conflicting_profiles = set()
    for profile, model, policy in rows:
        prior_model = profile_models.setdefault(profile, model)
        if prior_model != model:
            conflicting_profiles.add(profile)
        by_profile = grouped.setdefault(model, {})
        if profile in by_profile and by_profile[profile] != policy:
            # An inconsistent repeated observation cannot certify a whole group.
            by_profile[profile] = None
        else:
            by_profile[profile] = policy

    out = {}
    for model, profiles in grouped.items():
        if len(profiles) < 2 or conflicting_profiles.intersection(profiles):
            continue
        identities = {}
        for profile, policy in profiles.items():
            routes = policy.get("route_provenance") if type(policy) is dict else None
            if type(routes) is not list or len(routes) != 1:
                break
            identity = _audit_identity(routes[0])
            if identity is None or identity[-1] != model:
                break
            identities[profile] = identity
        else:
            identities_in_order = tuple(identities.values())
            if len({identity[0] for identity in identities_in_order}) != len(profiles):
                continue
            # Different labels for an otherwise identical safe shape are not
            # proof of distinct destinations/accounts; leave that group stock.
            if len({identity[1:] for identity in identities_in_order}) < len(profiles):
                # Two independent routes may share transport/protocol/provider.
                # Require exact distinct registered PRIVATE route definitions too.
                private_routes = [profiles[p]["route_provenance"][0] for p in profiles]
                without_labels = [{k: v for k, v in r.items() if k != "route_id"} for r in private_routes]
                if any(a == b for n, a in enumerate(without_labels) for b in without_labels[n + 1:]):
                    continue
            for profile, identity in identities.items():
                out[profile] = _VerifiedResumePeers(
                    identity, identities_in_order, profiles[profile])
    return out
