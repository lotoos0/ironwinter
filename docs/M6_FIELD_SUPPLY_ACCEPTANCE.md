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

## Persistent application and HTTP integration

Source-only field-supply-1/catalog-v21 adds bounded per-world field rules to the immutable rail snapshot. It is not selectable in GM/API world creation or operator CLI yet; existing snapshots/defaults remain unchanged. Migration0026 adds scoped courier/recipient foreign keys and immutable meeting identity/once-set settlement history. Both retained test-database upgrade and a fresh isolated database migration passed; alembic check reported no model differences. Main runtime/data remain at their prior activated version.

The authenticated supply quote/dispatch services reserve both courier provisions and actual food/fuel cargo, protect civilian food, stamp existing rail consent where applicable and retain immutable recipient stage/route identity. Shared world ordering processes real recipient arrivals/combat/recalls before same-time courier handover. Only actual co-location at the accepted stage/time may transfer supplies. Acceptance respects remaining provision demand and free capacity after live cargo/equipment/personnel. Fuel can remove the new leg's shortage penalty at that boundary; no elapsed movement or prior starvation is erased. Recalled/lost/missed/full deliveries retain exact physical loss/return behavior. Private mission views include only the caller's supply receipt.

Tests use the real authored source snapshot and explicitly labelled owned-army/shortage boundaries; they are not paid recruitment or browser evidence. Eight service cases and four HTTP cases cover actual transfer, forced adverse UUID ordering, same-time competing couriers, fuel restoration, normal return, both recalls, loss/full receiver, immutable identity/receipt, owner scope, CSRF, strict inputs/revision/stock rejection, private read-only projections, old-world inactivity and atomic interruption/retry. Combined supply/kernel/recall/rail-disruption/market regression42passed68.81seconds. Configured strict mypy135source files, Ruff,2Node locale tests,8Vitest tests, generated API and TypeScript/Vite848build passed. Known dependency directive/chunk warnings remain.

## Required before acceptance or activation

Implement complete PL/EN quote/dispatch/status/return UI, normal paid progression and real browser journeys. Extend finite boundary evidence for equipment/personnel, blocked rail receivers and cross-world linkage as needed; verify restart in a separate worker process. Activate explicit world selection only after those gates pass. Same-owner supply is implemented; cross-player friendly/allied permissions retain the M7 dependency and may not bypass private authorization. This is not completed M6 or1.0; protected interception and M7–M10 remain required.
