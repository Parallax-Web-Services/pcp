<?php

namespace App\Mcp;

use App\Services\SshWorker;
use Laravel\Mcp\Server;
use Laravel\Mcp\Server\Transport\StdioTransport;

/** This worker has no web route. Its host is fixed before the MCP client connects. */
final class SshServer extends Server
{
    protected string $version = '1.1.0';
    protected string $instructions = 'Read-only Linux diagnostics for one operator-configured host. No site inventory or shell access.';
    protected array $capabilities = [self::CAPABILITY_TOOLS => ['listChanged' => false]];

    public function __construct(StdioTransport $transport, SshWorker $worker)
    {
        parent::__construct($transport);
        $this->name = 'SSH health · '.$worker->profile->label;
        foreach ($worker->tools() as $name => $choices) {
            $this->tools[] = new SshHealthTool($worker, $name, $choices);
        }
    }
}
