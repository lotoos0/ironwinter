import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const resources = JSON.parse(readFileSync(new URL('../apps/web/src/locales.json', import.meta.url)));
function leaves(value, prefix = '') {
  return Object.entries(value).flatMap(([key, child]) => typeof child === 'object'
    ? leaves(child, prefix + key + '.') : [[prefix + key, child]]);
}

test('stationary patrol and field encounter map outcomes resolve in both languages', () => {
  for (const resource of Object.values(resources)) {
    for (const outcome of ['missed', 'blocked', 'lost', 'interrupted', 'victory', 'defeat', 'draw']) {
      assert.equal(typeof resource.translation.expeditionOutcomes['interception_' + outcome], 'string', outcome);
    }
    for (const key of ['nextCheck', 'recallConfirm', 'supplyMeeting', 'cargoLost']) assert.equal(typeof resource.translation.interceptionUI[key], 'string', key);
  }
});

for (const component of ['Chat', 'Moderation', 'AllianceRail', 'Treasury', 'AllianceIntel', 'Alliances', 'CityAttacks', 'Captivity', 'Interceptions', 'Reinforcements', 'ReinforcementDispatch']) test(`${component} controls resolve every literal translation in both languages`, () => {
  const source = readFileSync(new URL(`../apps/web/src/game/${component}.tsx`, import.meta.url), 'utf8');
  const keys = [...source.matchAll(/\bt\(['"]([^'"]+)['"]/g)].map(match => match[1]);
  assert.ok(keys.length > 0);
  for (const [language, resource] of Object.entries(resources)) {
    const translated = Object.fromEntries(leaves(resource.translation));
    for (const key of keys) assert.equal(typeof translated[key], 'string', `${language}: ${key}`);
  }
});
test('chat channels, filters, report categories and moderation actions have localized labels', () => {
  for (const { translation } of Object.values(resources)) {
    for (const key of ['global', 'regional', 'alliance', 'private', 'mute', 'block', 'spam', 'abuse', 'other'])
      assert.equal(typeof translation.chat[key], 'string', key);
    for (const decision of ['hide', 'silence_24h', 'dismiss']) {
      assert.equal(typeof translation.chat[decision], 'string', decision);
      assert.equal(typeof translation.auditActions['chat_' + decision], 'string', decision);
    }
    for (const error of ['not_active', 'message_unavailable', 'contact_unavailable', 'address_invalid', 'silenced', 'filter_limit'])
      assert.equal(typeof translation.errors['chat_' + error], 'string', error);
  }
});

test('Polish and English have identical nonempty translation keys and placeholders', () => {
  const english = Object.fromEntries(leaves(resources.en.translation));
  const polish = Object.fromEntries(leaves(resources.pl.translation));
  assert.deepEqual(Object.keys(english).sort(), Object.keys(polish).sort());
  for (const [key, value] of Object.entries(english)) {
    assert.ok(value.trim().length && polish[key].trim().length, key);
    assert.deepEqual((value.match(/\{\{\w+\}\}/g) || []).sort(), (polish[key].match(/\{\{\w+\}\}/g) || []).sort(), key);
  }
});
test('every versioned catalog building, faction and resource is translated', () => {
  for (const version of [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27]) {
  const catalog = JSON.parse(readFileSync(new URL(`../game-data/catalog-v${version}.json`, import.meta.url)));
  for (const locale of Object.values(resources)) {
    for (const id of Object.keys(catalog.buildings)) {
      assert.ok(locale.translation.buildings[id], id);
      assert.ok(locale.translation.buildingDescriptions[id], id);
    }
    for (const id of catalog.factions) assert.ok(locale.translation.factions[id], id);
    for (const id of Object.keys(catalog.starting_resources)) assert.ok(locale.translation.resourcesNames[id], id);
    if (catalog.military) {
      for (const terrain of Object.keys(catalog.military.combat.terrains)) assert.ok(locale.translation.terrainNames[terrain], terrain);
      for (const modifier of ['counter', 'terrain', 'cover', 'weather', 'supply', 'commander', 'armor', 'variance', 'recon']) {
        assert.ok(locale.translation.battleModifiers[modifier], modifier);
      }
      for (const id of Object.keys(catalog.military.units)) {
        assert.ok(locale.translation.units[id], id);
        assert.ok(locale.translation.unitDescriptions[id], id);
        assert.ok(locale.translation.militaryRoles[catalog.military.units[id].role], id);
        assert.ok(locale.translation.movementNames[catalog.military.units[id].movement], id);
      }
      for (const state of ['active', 'completed', 'cancelled']) assert.ok(locale.translation.jobStates[state], state);
    }
    if (catalog.research) {
      for (const [id, node] of Object.entries(catalog.research.technologies)) {
        assert.ok(locale.translation.technologies[id], id);
        for (const building of node.unlock_buildings || []) assert.ok(locale.translation.buildings[building], building);
        for (const effect of Object.keys(node.modifiers || {})) assert.ok(locale.translation.researchModifiers[effect], effect);
      }
    }
    if (catalog.outposts) {
      for (const kind of Object.keys(catalog.outposts.definitions)) {
        assert.ok(locale.translation.outpostKinds[kind], kind);
        assert.ok(locale.translation.outpostDescriptions[kind], kind);
      }
    }
    if (catalog.commanders) {
      for (const id of Object.keys(catalog.commanders.skills)) assert.ok(locale.translation.commanderSkills[id], id);
      for (const [id, item] of Object.entries(catalog.commanders.equipment)) {
        assert.ok(locale.translation.commanderItems[id], id);
        assert.ok(locale.translation.commanderSlots[item.slot], item.slot);
        assert.ok(locale.translation.commanderRarities[item.rarity], item.rarity);
        for (const a of Object.keys(item.attributes)) assert.ok(locale.translation.commanderAttributes[a], a);
      }
      for (const [id, special] of Object.entries(catalog.commanders.special_commanders || {})) {
        assert.ok(locale.translation.commanderNames[id], id);
        assert.ok(locale.translation.specialCommanderStories[id], id);
        assert.ok(locale.translation.commanderRarities[special.rarity], id);
      }
      for (let index = 0; index < 12; index++) assert.ok(locale.translation.commanderNames[`candidate_${index}`]);
    }
    if (catalog.npc) {
      for (const kind of Object.keys(catalog.npc.camps)) assert.ok(locale.translation.npcKinds[kind], kind);
      for (const phase of ['active', 'ruins']) assert.ok(locale.translation.npcPhases[phase], phase);
    }
  }
  }
});
