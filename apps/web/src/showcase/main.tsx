import {useState,useEffect} from 'react';
import {createRoot} from 'react-dom/client';
import {Branding, ItemSlot, NavigationButton, PanelFrame, PanelTabs, PrimaryActionButton,
  ResourceContainer, ResourceIcon, type NavigationKey, type ResourceKey} from '../design-system';
import quantities from '../art/starting-v31.json';
import './showcase.css';

const nav:Record<NavigationKey,string[]> = {
  city:['City','Miasto'],world:['World','Świat'],armies:['Armies','Armie'],commanders:['Commanders','Dowódcy'],
  research:['Research','Badania'],production:['Production','Produkcja'],trade:['Trade','Handel'],
  alliance:['Alliance','Sojusz'],quests:['Quests','Zadania'],reports:['Reports','Raporty']
};
const labels:Record<ResourceKey,string[]> = {
  coal:['Coal','Węgiel'],ore:['Iron ore','Ruda żelaza'],steel:['Steel','Stal'],oil:['Crude oil','Ropa naftowa'],
  fuel:['Fuel','Paliwo'],food:['Food','Żywność'],components:['Components','Komponenty'],credits:['Credits','Kredyty']
};
const resources = Object.keys(labels) as ResourceKey[];
function Gallery() {
  const [locale,setLocale] = useState<'pl'|'en'>(new URLSearchParams(location.search).get('lang')==='en'?'en':'pl');
  const [section,select] = useState<NavigationKey>('city');
  const [index,show] = useState(0);
  const lang = Number(locale==='pl');
  const t = (en:string,pl:string)=>lang?pl:en;
  useEffect(()=>{ document.documentElement.lang=locale; },[locale]);
  const item = resources[index];
  return <main>
    <header>
      <Branding/>
      <h1>UI-01 <span>/</span> {t('Design system','System interfejsu')}</h1>
      <div>{(['pl','en'] as const).map(l=><button key={l} lang={l} aria-pressed={locale===l}
        onClick={()=>setLocale(l)}>{l.toUpperCase()}</button>)}</div>
    </header>
    <div className="gallery">
      <PanelFrame>
        <h2>{t('Navigation','Nawigacja')}</h2>
        <nav>{(Object.keys(nav) as NavigationKey[]).map(key=>
          <NavigationButton key={key} icon={key} active={key===section} onClick={()=>select(key)}>
            {nav[key][lang]}
          </NavigationButton>)}</nav>
      </PanelFrame>
      <div className="samples">
        <PanelFrame frost>
          <PanelTabs label={t('Collection','Kolekcja')} tabs={[
            {label:t('Resources','Surowce'),content:<>
              <h2>{t('Starting resources','Zasoby początkowe')} · {t('Catalog','Katalog')} v31</h2>
              <div className="stock">{resources.map(name=><ResourceContainer key={name} name={name}
                locale={locale} label={labels[name][lang]} amount={quantities[name]}/>)}</div>
            </>},
            {label:t('Resource icons','Ikony surowców'),content:<div className="icons">{resources.map(name=>
              <figure key={name}><ResourceIcon name={name} size={96}/><figcaption>{labels[name][lang]}</figcaption></figure>)}</div>}
          ]}/>
        </PanelFrame>
        <div className="lower">
          <PanelFrame>
            <h2>{t('Item slots','Pola przedmiotów')}</h2>
            <div className="slots">{([48,64,96] as const).map(size=>
              <figure key={size}><ItemSlot size={size}><ResourceIcon name={item} size={size===48?64:size}/></ItemSlot>
                <figcaption>{size} px</figcaption></figure>)}</div>
            <p aria-live="polite">{labels[item][lang]} · {index+1} / {resources.length}</p>
            <progress aria-label={t('Icon position','Pozycja ikony')} max={resources.length} value={index+1}/>
          </PanelFrame>
          <PanelFrame>
            <h2>{t('Actions','Działania')}</h2>
            <div className="actions">
              <PrimaryActionButton onClick={()=>show((index+1)%resources.length)}>{t('Next resource icon','Następna ikona surowca')}</PrimaryActionButton>
              <PrimaryActionButton disabled={!index} onClick={()=>show(0)}>{t('Return to first icon','Wróć do pierwszej ikony')}</PrimaryActionButton>
            </div>
          </PanelFrame>
          <PanelFrame>
            <h2>{t('Selection','Wybór')}</h2>
            <Branding variant="emblem" alt=""/>
            <p aria-live="polite">{nav[section][lang]}</p>
          </PanelFrame>
        </div>
      </div>
    </div>
  </main>;
}

createRoot(document.getElementById('root')!).render(<Gallery/>);
