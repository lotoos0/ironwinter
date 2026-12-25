/// <reference types="vite/client" />
import { useId, useState, type ComponentProps, type ReactNode } from 'react';
const marks = import.meta.glob<string>('../art/kit/runtime/branding/*.webp', { eager:true, query:'?url', import:'default' });
import '../art/slices.css';
import './system.css';

export type NavigationKey = 'city'|'world'|'armies'|'commanders'|'research'|'production'|'trade'|'alliance'|'quests'|'reports';
export type ResourceKey = 'coal'|'ore'|'steel'|'oil'|'fuel'|'food'|'components'|'credits';
const icons = import.meta.glob<string>('../art/icons/resources/*.webp', { eager:true, query:'?url', import:'default' });

export function ResourceIcon({name, size=32, alt=''}: {name:ResourceKey; size?:32|64|96; alt?:string}) {
  const src = (width:number) => icons['../art/icons/resources/'+name+'--hud--'+width+'w.webp'];
  if (!src(size)) return alt || null;
  return <img alt={alt} width={size} height={size} src={src(size)} loading={size===96?'lazy':'eager'}
    srcSet={[32,64,96].map(w=>src(w)+' '+w+'w').join(', ')} sizes={size+'px'}/>;
}

export function Branding({variant='logo', alt='IRONWINTER'}:{variant?:'logo'|'emblem'; alt?:string}) {
  const path='../art/kit/runtime/branding/ui_'+variant+'_ironwinter';
  const normal=marks[path+'.webp'], retina=marks[path+'--2x.webp'];
  if (!normal) return alt ? <strong>{alt}</strong> : null;
  return <img className={'iw-'+variant} src={normal} srcSet={normal+' 1x, '+retina+' 2x'} alt={alt}/>;
}

export function FrostOverlay() {
  return <span aria-hidden="true" className="iw-frost"><span/></span>;
}

export function PanelFrame({children, frost=false}:{children:ReactNode; frost?:boolean}) {
  return <div className="iw-panel iw-art-ui_panel_frame">{children}{frost && <FrostOverlay/>}</div>;
}

type Button = ComponentProps<'button'>;
export function NavigationButton({icon, active, ...props}: Button & {icon?:NavigationKey; active:boolean}) {
  return <button type="button" {...props} aria-current={active?'page':undefined}
    className={'iw-nav iw-art-ui_nav_button_'+(active?'active':'default')}>
    {icon && <span aria-hidden="true" data-icon={icon}/>}{props.children}
  </button>;
}

export function PrimaryActionButton(props: Button) {
  return <button type="button" {...props} className="iw-primary iw-art-ui_button_primary"/>;
}

export function PanelTabs({label,tabs}:{label:string; tabs:readonly {label:string; content:ReactNode}[]}) {
  const id = useId();
  const [selected,setSelected] = useState(0);
  const current = tabs[selected] ? selected : 0;
  return <>
    <div role="tablist" aria-label={label} className="iw-tabs">
      {tabs.map((tab,i)=><button type="button" role="tab" id={id+'-tab'+i} key={i}
        aria-controls={id+'-panel'+i} aria-selected={current===i} tabIndex={current===i?0:-1}
        className={'iw-art-ui_tab_'+(current===i?'active':'default')}
        onClick={()=>setSelected(i)} onKeyDown={event=>{
          const next = new Map([['ArrowRight',(i+1)%tabs.length],['ArrowLeft',(i+tabs.length-1)%tabs.length],
            ['Home',0],['End',tabs.length-1]]).get(event.key);
          if(next===undefined) return;
          event.preventDefault();
          setSelected(next);
          document.getElementById(id+'-tab'+next)?.focus();
        }}>{tab.label}</button>)}
    </div>
    {tabs.map((tab,i)=><div key={i} role="tabpanel" tabIndex={0} id={id+'-panel'+i}
      aria-labelledby={id+'-tab'+i} hidden={current!==i}>{tab.content}</div>)}
  </>;
}

export function ItemSlot({size,children}:{size:48|64|96;children:ReactNode}) {
  return <div className={'iw-slot iw-size-'+size}>{children}</div>;
}

export function ResourceContainer({name,label,amount,locale,rate}:{name:ResourceKey; label:string; amount:number; locale:'pl'|'en';rate?:ReactNode}) {
  return <div className="iw-resource iw-art-ui_resource_container">
    <ResourceIcon name={name}/><span>{label}</span><strong>{new Intl.NumberFormat(locale).format(amount)}</strong>
    {rate}
  </div>;
}
