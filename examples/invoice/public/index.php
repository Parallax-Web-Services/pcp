<?php
declare(strict_types=1);
session_set_cookie_params(['secure' => true, 'httponly' => true, 'samesite' => 'Strict']);
session_start();
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');
$_SESSION['csrf'] ??= bin2hex(random_bytes(24));
$db = new PDO(
    'mysql:unix_socket=' . getenv('PCP_DB_SOCKET') . ';dbname=' . getenv('PCP_DB_NAME') . ';charset=utf8mb4',
    getenv('PCP_DB_USER'), null,
    [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION, PDO::ATTR_EMULATE_PREPARES => false]
);
$error = null;
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if (!is_string($_POST['csrf'] ?? null) || !hash_equals($_SESSION['csrf'], $_POST['csrf'])) {
        http_response_code(403);
        exit('Invalid form token');
    }
    if (($_POST['action'] ?? '') === 'login') {
        $find = $db->prepare('SELECT id, password_hash FROM accounts WHERE email = ?');
        $find->execute([$_POST['email'] ?? '']);
        $account = $find->fetch(PDO::FETCH_ASSOC);
        if ($account && password_verify($_POST['password'] ?? '', $account['password_hash'])) {
            session_regenerate_id(true);
            $_SESSION['account'] = (int) $account['id'];
        } else {
            $error = 'Invalid login.';
        }
    } elseif (($_POST['action'] ?? '') === 'create' && isset($_SESSION['account'])) {
        $ref = $_POST['reference'] ?? '';
        if (is_string($ref) && preg_match('/^[A-Z0-9-]{1,32}$/D', $ref) === 1) {
            $db->prepare('INSERT INTO invoices (account_id, reference) VALUES (?, ?)')->execute([$_SESSION['account'], $ref]);
        } else {
            $error = 'Use 1–32 uppercase letters, numbers or hyphens.';
        }
    }
}
$authenticated = isset($_SESSION['account']);
$references = [];
if ($authenticated) {
    $q = $db->prepare('SELECT reference FROM invoices WHERE account_id = ? ORDER BY reference');
    $q->execute([$_SESSION['account']]);
    $references = $q->fetchAll(PDO::FETCH_COLUMN);
}
$release = trim(file_get_contents(dirname(__DIR__) . '/VERSION'));
http_response_code($authenticated ? ($error ? 422 : 200) : 401);
if (str_contains($_SERVER['HTTP_ACCEPT'] ?? '', 'application/json')) {
    header('Content-Type: application/json');
    echo json_encode(['release' => $release, 'authenticated' => $authenticated, 'csrf' => $_SESSION['csrf'], 'invoices' => $references, 'error' => $error], JSON_THROW_ON_ERROR);
    exit;
}
function h(string $s): string { return htmlspecialchars($s, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8'); }
?>
<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Invoice desk</title>
<style>body{font:16px/1.55 Inter,system-ui,sans-serif;background:#eff4ef;color:#19392e;margin:0}main{max-width:580px;margin:10vh auto;padding:28px;background:#fff;border:1px solid #d4e2d7;border-radius:12px}header{display:flex;align-items:center;justify-content:space-between}h1{letter-spacing:-.05em}label{display:block;margin:12px 0}input,button{font:inherit;padding:8px;border:1px solid #aabbb0;border-radius:6px}button{background:#215d48;color:#fff;padding:8px 15px}li{padding:7px 0;border-bottom:1px solid #e6ede7}</style>
<main><header><h1>Invoice desk</h1><span><?= h($release) ?></span></header>
<?php if ($error): ?><p role="alert"><?= h($error) ?></p><?php endif; ?>
<form method="post"><input type="hidden" name="csrf" value="<?= h($_SESSION['csrf']) ?>">
<?php if ($authenticated): ?><ul><?php foreach ($references as $ref): ?><li><?= h($ref) ?></li><?php endforeach; ?></ul><input type="hidden" name="action" value="create"><label>Invoice reference <input name="reference" required maxlength="32"></label><button>Add invoice</button>
<?php else: ?><input type="hidden" name="action" value="login"><label>Email <input name="email" type="email" autocomplete="username" required></label><label>Password <input name="password" type="password" autocomplete="current-password" required></label><button>Sign in</button><?php endif; ?></form></main></html>
