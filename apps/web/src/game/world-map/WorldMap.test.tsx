import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { expect, it, vi } from 'vitest';
import type { City, Identity } from '../../api/client';
import type { GameCommand } from '../useCommand';
import { WorldMap } from '../WorldMap';
import { ScoutDispatch } from '../Scout';
import { mapKey } from './mapTarget';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({t: (key: string) => key, i18n: {language:'en'}}),
}));

const props = {
  identity: {email:'player'} as Identity,
  city: {world:{id:'world'},clock:{game_us:0},quantity_scale:1000} as City,
  command: {busy:false} as GameCommand,
  stale:false,
};

it('renders a native picker without WebGL and keeps unknown and historical fields separate', () => {
  const client = new QueryClient();
  client.setQueryData(mapKey('player','world',{x:null,y:null,size:16}), {
    origin:{x:1,y:0},size:256,tiles:[
      {x:0,y:0,visibility:'explored',intel:{terrain:'black_forest',city:{name:'Historical contact'}}},
      {x:1,y:0,visibility:'unknown',intel:{terrain:'hidden',resource:'oil',city:{name:'Hidden city'}}},
    ],
  });
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <WorldMap {...props} onReport={vi.fn()}/>
  </QueryClientProvider>);
  expect(html).toContain('<select');
  expect(html).toContain('value="1,0" selected=""');
  expect(html).toContain('mapUI.unknownExplanation');
  expect(html).toContain('terrainNames.black_forest');
  expect(html).not.toContain('Historical contact');
  expect(html).not.toContain('Hidden city');
  expect(html).not.toContain('terrainNames.hidden');
  expect(html).not.toContain('resourcesNames.oil');
  client.clear();
});

it('does not render a dispatch button for a quote returned for a different tile', () => {
  const client = new QueryClient();
  const units = [{unit:'test',count:1}];
  client.setQueryData(['game','player','military','world'], {
    armies:[{id:'one',kind:'field',status:'stationed',units}],
  });
  function render(x: number) {
    client.setQueryData(['mission-quote','player','world','one',units,0,3,4,false,undefined],
      {army_id:'one',target:{x,y:4},duration_us:1000,cost:{}});
    return renderToStaticMarkup(<QueryClientProvider client={client}>
      <ScoutDispatch {...props} x={3} y={4} atHome={false}/>
    </QueryClientProvider>);
  }
  expect(render(2)).not.toContain('missionUI.dispatch');
  expect(render(3)).toContain('missionUI.dispatch');
  client.clear();
});

it.each([true,false])('keeps operations mounted and respects optional capabilities (%s)', available => {
  const client = new QueryClient();
  const city = {...props.city, outposts_available:available,
    field_supply_rules:available ? {friendly:true} : null} as City;
  client.setQueryData(['game','player','boss-rewards','world',0],[]);
  client.setQueryData(['game','player','raids','world',0],{rules:null,raids:[]});
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <WorldMap {...props} city={city} onReport={vi.fn()}/>
  </QueryClientProvider>);
  expect(html.match(/role="tab"/g)).toHaveLength(available ? 5 : 3);
  expect(html.match(/role="tabpanel"/g)).toHaveLength(available ? 5 : 3);
  expect(html.match(/aria-selected="true"/g)).toHaveLength(1);
  expect(html).toContain('mapUI.noRewards');
  expect(html).toContain('mapUI.noRaids');
  expect(html.includes('mapUI.logistics')).toBe(available);
  expect(html.includes('mapUI.outposts')).toBe(available);
  client.clear();
});
