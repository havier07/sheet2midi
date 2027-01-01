type Props={checked:boolean;change:(value:boolean)=>void;label:string}
export function ToggleSwitch({checked,change,label}:Props) {
  return <button type="button" className="switch" role="switch" aria-label={label}
    aria-checked={checked} onClick={()=>change(!checked)}/>
}

export function ModernCheckbox({checked,change,label}:Props) {
  return <button type="button" className="checkBox" role="checkbox" aria-label={label}
    aria-checked={checked} onClick={()=>change(!checked)}>
    <svg viewBox="0 0 16 16" aria-hidden><path pathLength="1" d="M3 8l3 3 7-7"/></svg>
  </button>
}
