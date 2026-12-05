import {Brand} from './Brand';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {readSession,errorMessage,type Session} from './api';
import {Login} from './Login';import {Account} from './Account';
export function App(){
  const cache=useQueryClient();const query=useQuery({queryKey:['session'],queryFn:readSession,retry:false,refetchOnWindowFocus:false});
  // A change of who is signed in drops every cached read first, so the next customer in this tab never sees the previous one's
  // conversations or messages (cached for gcTime) while the first reads are in flight, or for good if those reads fail.
  const signedAs=(session:Session|null)=>{cache.removeQueries({predicate:q=>q.queryKey[0]!=='session'});cache.setQueryData(['session'],session);};
  return <div className="shell"><header className="brand-header"><Brand/></header><main>
    {query.isPending?<p role="status">正在检查会话…</p>:query.isError?<section><h1>暂时无法连接</h1><p role="alert">{errorMessage(query.error)}</p><button onClick={()=>void query.refetch()}>重试</button></section>:query.data?<Account session={query.data} onLogout={()=>signedAs(null)}/>:<Login onLogin={signedAs}/>}
  </main><footer>NexLoop · 持续运营</footer></div>;
}
