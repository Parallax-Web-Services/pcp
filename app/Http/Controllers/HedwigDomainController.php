<?php

namespace App\Http\Controllers;

use App\Services\HedwigDns;
use App\Services\HedwigDomains;
use Illuminate\Database\UniqueConstraintViolationException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;

final class HedwigDomainController
{
    public function __construct(private HedwigDomains $domains) {}

    public function index()
    {
        $domains = $this->domains->query()->orderBy('domain')->paginate(25);

        return view('hedwig.domains', compact('domains'));
    }

    public function store(Request $request)
    {
        $input = $request->post('domain');
        $domain = is_string($input) ? strtolower(trim($input)) : '';
        if (str_ends_with($domain, '.')) {
            $domain = substr($domain, 0, -1);
        }
        if (!filter_var($domain, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)
            || !preg_match('/\.[a-z][a-z0-9-]*[a-z0-9]$/D', $domain)
            || preg_match('/\.(?:localhost|internal|local|onion|lan)$/D', $domain)
            || strlen($domain) > 253) {
            throw ValidationException::withMessages(['domain' => 'Enter a domain such as example.com without a scheme, wildcard or path.']);
        }
        $selector = $this->selector($request, $domain);
        try {
            $id = $this->domains->add($domain, $selector, $request->user()->id);
        } catch (UniqueConstraintViolationException) {
            throw ValidationException::withMessages(['domain' => 'That sender domain is already listed in HEDWIG.']);
        }

        return to_route('hedwig.domains.show', $id)->with('status', 'Sender domain added. DNS and mail delivery are unchanged.');
    }

    public function show(int $id, HedwigDns $dns)
    {
        $sender = $this->domains->query()->where('d.id', $id)->firstOrFail();
        $records = $dns->check(false, $sender);

        return view('hedwig.domain', compact('sender', 'records'));
    }

    public function refresh(int $id, HedwigDns $dns)
    {
        $sender = $this->domains->query()->where('d.id', $id)->firstOrFail();
        $dns->check(true, $sender);

        return to_route('hedwig.domains.show', $id)->with('status', 'DNS checks refreshed for '.$sender->domain.'.');
    }

    public function changeSelector(Request $request, int $id)
    {
        $sender = $this->domains->query()->where('d.id', $id)->firstOrFail();
        $selector = $this->selector($request, $sender->domain);
        DB::table('hedwig_domains')->where('id', $id)->update(['selector' => $selector]);

        return to_route('hedwig.domains.show', $id)->with('status', 'Selector updated. Review the new DKIM host name before publishing.');
    }

    private function selector(Request $request, string $domain): string
    {
        $value = $request->post('selector', config('hedwig.selector'));
        if (!is_string($value) || !preg_match('/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/iD', $value)
            || strlen($value.'._domainkey.'.$domain) > 253) {
            throw ValidationException::withMessages(['selector' => 'Enter a valid DKIM selector that fits this domain. Use letters, digits and internal hyphens.']);
        }

        return strtolower($value);
    }

    public function script()
    {
        return response()->file(public_path('hedwig.js'), ['Content-Type' => 'text/javascript; charset=UTF-8']);
    }
}
