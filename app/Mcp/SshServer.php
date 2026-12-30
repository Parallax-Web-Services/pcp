<?php

namespace App\Mcp;

use Laravel\Mcp\Server;
use Laravel\Mcp\Server\Transport\StdioTransport;

/** This worker has no web route. Its host is fixed before the MCP client connects. */
final class SshServer extends Server
{
    protected string $name = 'SSH host health';
    protected string $version = '1.0.0';
    protected string $instructions = 'Read-only Linux health for one operator-configured host. No site inventory or shell access.';
    protected array $capabilities = [self::CAPABILITY_TOOLS => ['listChanged' => false]];

    public function __construct(StdioTransport $transport, string $alias)
    {
        parent::__construct($transport);
        $this->tools = [new SshHealthTool($alias)];
    }
}
