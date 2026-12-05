// @vitest-environment jsdom
// Review finding (2026-12-04): signing out kept the React Query cache, so the next customer to sign in in the same tab saw the
// previous customer's conversation list until the first read came back (or for good if it failed). A change of who is signed in
// now drops every cached read first.
import {createElement as h,act} from 'react';
import {createRoot,type Root} from 'react-dom/client';
import {QueryClient,QueryClientProvider} from '@tanstack/react-query';
import {afterEach,beforeEach,expect,test,vi} from 'vitest';
import {App} from '../src/App';

(globalThis as {IS_REACT_ACT_ENVIRONMENT?:boolean}).IS_REACT_ACT_ENVIRONMENT=true;
let root:Root;let box:HTMLDivElement;
beforeEach(()=>{box=document.createElement('div');document.body.append(box);root=createRoot(box);});
afterEach(()=>{act(()=>root.unmount());box.remove();vi.unstubAllGlobals();vi.restoreAllMocks();});
const settle=async()=>{for(let i=0;i<8;i++)await act(async()=>{await new Promise(r=>setTimeout(r,10));});};
const json=(body:unknown,status=200)=>new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json'}});
const never=()=>new Promise<Response>(()=>{});
const session=(principal:string)=>({authenticated:true,tenant_id:'synthetic-tenant',principal_id:principal,restricted:false});
const A_CONVERSATION='a'.repeat(64);

test('after one customer signs out, the next one to sign in never sees the previous conversation list',async()=>{
  let who:'a'|'b'='a';let signedIn=true;
  vi.stubGlobal('fetch',vi.fn(async(path:string)=>{
    if(path==='/api/v1/auth/session')return signedIn?json(session('synthetic-a')):json({},401);
    if(path==='/api/v1/auth/csrf')return json({...session('synthetic-'+who),csrf_token:'synthetic-csrf'});
    if(path==='/api/v1/auth/logout'){signedIn=false;return json({});}
    if(path==='/api/v1/auth/login'){who='b';signedIn=true;return json({...session('synthetic-b'),csrf_token:'synthetic-csrf'});}
    if(path==='/api/v1/conversations')return who==='a'
      ?json({items:[{id:A_CONVERSATION,consumer_id:'c'.repeat(64),world_id:'real',revision:1}],next_cursor:null})
      :never();  // the second customer's first read is still in flight
    return never();
  }));
  act(()=>root.render(h(QueryClientProvider,{client:new QueryClient({defaultOptions:{queries:{retry:false}}})},h(App))));
  await settle();
  expect(box.querySelector(`option[value="${A_CONVERSATION}"]`)).not.toBeNull();

  act(()=>[...box.querySelectorAll('button')].find(b=>b.textContent==='退出登录')!.click());await settle();
  expect(box.querySelector('#login-title')).not.toBeNull();

  const input=(id:string,value:string)=>{const el=box.querySelector<HTMLInputElement>('#'+id)!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(el,value);el.dispatchEvent(new Event('input',{bubbles:true}));};
  act(()=>{input('username','synthetic-b');input('password','synthetic-password');});
  act(()=>box.querySelector<HTMLFormElement>('.login-form')!.requestSubmit());await settle();

  expect(box.textContent).toContain('已登录 NexLoop');
  expect(box.querySelector(`option[value="${A_CONVERSATION}"]`)).toBeNull();
  expect(box.textContent).toContain('正在读取你的对话…');
});
