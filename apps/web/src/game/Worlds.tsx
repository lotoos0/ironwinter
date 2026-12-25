import { FactionEffects } from './FactionEffects';
import { Branding, PrimaryActionButton } from '../design-system';
import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api, type Identity, type World } from '../api/client';
import type { components } from '../api/schema';
import { ErrorNotice, gameDate, Pagination } from './common';
import type { GameCommand } from './useCommand';

const factions = ['black_oil', 'iron_rail', 'eternal_flame', 'foundry'] as const;
export function Worlds({ identity, command, enter }: {
  identity: Identity; command: GameCommand; enter: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const [offset, setOffset] = useState(0);
  const [showMedals, setShowMedals] = useState(false);
  const [medalOffset, setMedalOffset] = useState(0);
  const medals = useQuery({ queryKey: ['game', identity.email, 'season-medals', medalOffset],
    queryFn: () => api.medals(medalOffset), enabled: showMedals });
  const [joining, setJoining] = useState<World | null>(null);
  const [chosenFaction, setChosenFaction] = useState<typeof factions[number]>('black_oil');
  useEffect(() => {
    if (joining) document.querySelector<HTMLInputElement>('.join-panel input')?.focus();
  }, [joining]);
  const profiles = useQuery({ queryKey: ['game', identity.email, 'faction-rules', joining?.id],
    queryFn: () => api.factions(joining!.id), enabled: joining !== null, retry: false });
  const worlds = useQuery({ queryKey: ['game', identity.email, 'worlds', offset],
    queryFn: () => api.worlds(offset), refetchInterval: 15000 });
  return <section className="server-lobby">
    <div className="lobby-title"><Branding variant="emblem" alt=""/>
      <div><p className="eyebrow">{t('worldsEyebrow')}</p><h1>{t('worlds')}</h1><p>{t('worldsIntro')}</p></div>
    </div>
    <button className="secondary" aria-expanded={showMedals} onClick={() => setShowMedals(!showMedals)}>
      {t('season.medals')}
    </button>
    {showMedals && <section className="panel" aria-label={t('season.medals')}>
      <ErrorNotice error={medals.error} retry={() => void medals.refetch()}/>
      {medals.isPending && <p role="status">{t('waiting')}</p>}
      {!medals.isError && medals.data && <>
        {medals.data.length === 0 && <p>{t('season.noMedals')}</p>}
        <ul>{medals.data.map(medal => <li key={medal.world_id}>{t('season.medal', {
          place: medal.place, world: medal.world_name, end: gameDate(medal.ended_us, i18n.language),
        })}</li>)}</ul>
        {(medalOffset > 0 || medals.data.length === 25) && <Pagination offset={medalOffset}
          count={medals.data.length} size={25} onChange={setMedalOffset}/>}
      </>}
    </section>}
    <ErrorNotice error={worlds.error} retry={() => void worlds.refetch()}/>
    {worlds.isPending && <p role="status">{t('waiting')}</p>}
    {worlds.data?.length === 0 && <p className="notice">{t('noWorlds')}</p>}
    {!joining && <><div className="world-list">{worlds.data?.map(world => <article key={world.id} className="panel world-card">
      <div><span className="eyebrow">{t(`worldMode.${world.mode}`)} · ×{world.speed}</span><h2>{world.name}</h2></div>
      <button className="iw-art-ui_nav_button_default" disabled={command.busy || worlds.isError} onClick={() => world.joined ? enter(world.id) : setJoining(world)}>
        {t(world.joined ? 'enterCity' : 'joinWorld')}</button>
    </article>)}</div>
    {worlds.data && <Pagination offset={offset} count={worlds.data.length} size={50} onChange={setOffset}/>}</>}
    {joining && <section className="panel join-panel" aria-labelledby="join-heading"><h2 id="join-heading">{t('foundCity', { world: joining.name })}</h2>
      <form onSubmit={event => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        const body: components['schemas']['JoinWorld'] = { city_name: String(data.get('name')).trim(),
          faction: String(data.get('faction')) as typeof factions[number] };
        command.run(`/worlds/${joining.id}/join`, body, () => enter(joining.id));
      }}><label>{t('cityName')}<input name="name" minLength={3} maxLength={64} required autoComplete="off"/></label>
        <label>{t('faction')}<select name="faction" value={chosenFaction} onChange={event => setChosenFaction(event.target.value as typeof factions[number])}>{factions.map(faction => <option value={faction} key={faction}>{t(`factions.${faction}`)}</option>)}</select></label>
        <ErrorNotice error={profiles.error} retry={() => void profiles.refetch()}/>
        <FactionEffects profile={profiles.data?.[chosenFaction]}/>
        <p>{t('factionPermanent')}</p><PrimaryActionButton type="submit" disabled={command.busy || profiles.isPending || profiles.isError}>{t('confirmFoundCity')}</PrimaryActionButton>
        <button className="secondary" type="button" disabled={command.busy} onClick={() => setJoining(null)}>{t('close')}</button>
      </form></section>}
  </section>;
}
