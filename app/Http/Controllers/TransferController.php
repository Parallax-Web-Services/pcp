<?php

namespace App\Http\Controllers;

use App\Models\ImportBatch;
use App\Models\SiteArchive;
use App\Services\TransferQueue;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

class TransferController
{
    public function __construct(private TransferQueue $queue) {}

    private function enabled(): void
    {
        abort_if(config('pcp.native_socket'), 404);
    }

    private function hostname(): array
    {
        return ['required','string','max:253','regex:/\A(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\z/D'];
    }

    public function create(Request $request)
    {
        $this->enabled();
        $mode = $request->query('from','live');
        abort_unless(in_array($mode, ['live','backup'], true), 404);
        $connected = [];
        if ($mode === 'live') {
            foreach (ImportBatch::orderByDesc('created_at')->cursor() as $batch) {
                $server = $batch->document['sourceServer'] ?? null;
                if (! $server || ! $this->queue->connection($server)) { continue; }
                foreach ($batch->document['sites'] as $row) {
                    if (in_array($row['decision']['action'], ['review','migrate'], true) && $row['documentRoot'] &&
                        $row['documentRoot'] === $row['filesRoot'] && $this->queue->connection($server,$row['domain'])) {
                        $connected[$batch->getRouteKey().'/'.$row['domain']] = $row['domain'].' · '.$server;
                    }
                }
            }
        }
        return view('transfer-create', ['mode'=>$mode,'connected'=>$connected,'token'=>bin2hex(random_bytes(32))]);
    }

    public function store(Request $request)
    {
        $this->enabled();
        $data = $request->validate(['token'=>['required','regex:/^[a-f0-9]{64}$/D'],'mode'=>'required|in:account,connected,backup',
            'destination'=>['nullable',...array_slice($this->hostname(),1)]]);
        $id=$data['token'];
        $target=$data['destination'] ?? (($data['mode'] === 'backup' ? 'restore-' : 'preview-').substr($id, 0, 12).'.pcp.test');
        SiteArchive::checkDestinations([$target]);
        if ($data['mode'] === 'connected') {
            $data=$request->validate(['selection'=>['required','string','max:295','regex:/^[a-f0-9-]{36}\/[a-z0-9.-]+$/D']]);
            [$key,$domain]=explode('/',$data['selection'],2);
            $batch=ImportBatch::findOrFail(str_replace('-','',$key));
            $row=$batch->siteRow($domain);
            abort_unless(in_array($row['decision']['action'],['review','migrate'],true),409,'This site has a different saved decision.');
            $row['decision']['action']='migrate';
            $id=$this->queue->reviewed($batch,$row,$target,$id);
        } else {
            $mode=$data['mode'];
            $options=$request->validate(['source'=> $mode==='account' ? $this->hostname() : ['nullable',...array_slice($this->hostname(),1)],
                'documentRoot'=>'nullable|string|max:1024', 'database'=>['nullable','regex:/^[a-zA-Z0-9_][a-zA-Z0-9_$-]{0,63}$/D'],
                'filesOnly'=>'sometimes|boolean']);
            $spec=['mode'=>$mode,'destination'=>$target,'source'=>$options['source']??null,'documentRoot'=>$options['documentRoot']??'public_html',
                'database'=>$options['database']??null,'filesOnly'=>$request->boolean('filesOnly')];
            $secret=null;
            if ($mode==='account') {
                $fields=$request->validate(['host'=>['required','string','max:253',function ($field,$host,$fail) {
                    if (! filter_var($host,FILTER_VALIDATE_IP) && ! filter_var($host,FILTER_VALIDATE_DOMAIN,FILTER_FLAG_HOSTNAME)) {
                        $fail('Enter a valid SSH hostname or IP address.');
                    }
                }],'user'=>['required','regex:/^[a-z][a-z0-9_]{0,31}$/D'],
                    'port'=>'required|integer|min:1|max:65535','fingerprint'=>['required','regex:#^SHA256:[A-Za-z0-9+/]{43}$#D'],
                    'password'=>'required_without:key|nullable|string|max:4096','key'=>'nullable|file|max:64']);
                $spec+=['host'=>$fields['host'],'user'=>$fields['user'],'port'=>(int)$fields['port'],'fingerprint'=>$fields['fingerprint'],
                    'authentication'=>$request->hasFile('key') ? 'key' : 'password'];
                $secret=$request->hasFile('key') ? $request->file('key')->getContent() : $fields['password'];
            } else {
                $fields=$request->validate(['size'=>'required|integer|min:1|max:'.TransferQueue::MAX_BYTES]);
                $spec['size']=(int)$fields['size'];
            }
            $this->queue->create($id,$spec,$secret);
        }
        $url=route('transfers.show',$id);
        return $request->expectsJson() ? response()->json(['url'=>$url, 'chunk'=>route('transfers.chunk',$id),'chunkSize'=>TransferQueue::CHUNK]) : redirect($url);
    }

    public function upload(Request $request, string $id)
    {
        $this->enabled();
        $data=$request->validate(['offset'=>'required|integer|min:0','chunk'=>'required|file|max:2048']);
        return response()->json($this->queue->chunk($id,(int)$data['offset'],$request->file('chunk')));
    }

    public function show(Request $request, string $id)
    {
        $this->enabled();
        $job=$this->queue->job($id);
        if ($request->expectsJson()) {
            return response()->json($job);
        }
        $deleted = SiteArchive::onlyTrashed()->where('domain', $job['destination'])->exists();
        return view('transfer-status', compact('job', 'deleted'));
    }

    public function retry(string $id)
    {
        $this->enabled();
        $this->queue->retry($id);
        return to_route('transfers.show', $id);
    }

    public function run(Request $request, ImportBatch $batch)
    {
        $this->enabled();
        $data=$request->validate(['version'=>['required','regex:/^[a-f0-9]{64}$/D']]);
        DB::transaction(function () use ($batch,$data) {
            $batch=ImportBatch::lockForUpdate()->findOrFail($batch->id);
            abort_unless(isset($batch->document['sourceServer']) && hash_equals(TransferQueue::reviewVersion($batch),$data['version']),409,'The review changed. Reload before starting.');
            $rows=collect($batch->document['sites'])->whereIn('decision.action',['migrate','archive']);
            abort_if($rows->isEmpty(),422,'Choose at least one site to migrate or archive.');
            SiteArchive::checkDestinations($rows->where('decision.action', 'migrate')->pluck('domain')->all());
            foreach ($rows as $row) { abort_unless($this->queue->connection($batch->document['sourceServer'],$row['domain']),422,'A selected site is outside the connected source scope.'); }
            foreach ($rows as $row) { $this->queue->reviewed($batch,$row,$row['domain']); }
        },3);
        return to_route('imports.show',$batch)->withFragment('transfer-jobs')->with('status','Your saved choices have been queued.');
    }
}
