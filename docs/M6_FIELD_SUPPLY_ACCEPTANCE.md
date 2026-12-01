# M6 field-army supply

This slice is in implementation, not accepted. Existing physical outpost deliveries are preserved; they do not prove that a moving field army can receive supplies. IRONWINTER1.0 still requires the complete field-supply path and protected multiplayer interactions.

## Physical meeting rules

The courier carries a player's selected food/fuel plus its own paid journey provisions. Dispatch fixes a recipient mission, physical tile, arrival stage and timestamp. Planning examines a bounded chronological set of future recipient arrivals. A courier may wait on approach within a versioned limit; that time consumes its real provisions. Return weather starts at the actual meeting time. Existing travel-1/rail-travel-1 plans and rail consent remain unchanged.

Handover requires the recipient to actually reach the accepted meeting under the same authorization and mission identity. It must not chase a changed destination or deposit into a vanished/recalled/destroyed target. Unaccepted supplies remain on the courier for physical return. Food takes priority over fuel; existing recipient cargo/equipment/personnel cannot be displaced. Existing fractional stock is retained exactly. Feeding cannot undo starvation casualties incurred before meeting. Allied recipients require explicit M7 permissions; ownership alone must not grant access to another player's private armies or missions.

## Current evidence

- app/exploration/travel.py adds plan_rendezvous without changing existing plan_travel callers or serialized plan shapes. It rejects unreachable meetings or excessive approach waits, accounts for paid waiting and recomputes return timing from the actual meeting.
- app/logistics/supply.py implements strict bounded rules, physical Arrival/Rendezvous selection and conserved whole-milli exchange into exact recipient inventory numerators. Invalid input fails before inventory mutation. Unexpected route errors remain visible.
- test_field_supply.py covers real authored air courier/ground recipient geometry, wait cost/limits, zero-wait compatibility, return weather, actual rail paths/off-track rejection, bounded work, invalid chronology, immutable-meeting validation, partial/full cargo space, fractional conservation and strict invalid input rejection.
- Local exact-source tests: field supply, existing travel and aircraft kernel24passed0.30seconds. Ruff passed; explicit-config strict mypy131source files passed. Docker field/travel/air/rail-routes/recall regression37passed11.29seconds, existing Starlette/AnyIO warning only.

## Required before acceptance or activation

Add validated per-world activation; persistent scoped courier/recipient linkage and exactly-once handover receipts; authenticated owner/permission checks and transactional reservation; deterministic recipient-before-courier event ordering; real arrival/missed-meeting/recall/loss/return handling and private read projections. Integrate actual occupied cargo and equipment, remaining provision demand and live shortages without retroactive healing or skipped event boundaries. Implement complete PL/EN quote/dispatch/status/return UI, normal paid progression and real browser journeys. Verify retries, process interruption, concurrent meetings, world/account isolation and migration compatibility. No new world selector or production endpoint is exposed by the pure kernel alone. Protected interception and M7–M10 remain required.
