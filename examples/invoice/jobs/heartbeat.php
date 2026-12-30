<?php
declare(strict_types=1);
if (PHP_SAPI !== 'cli') {
    exit(1);
}
$db = new PDO('mysql:unix_socket=' . getenv('PCP_DB_SOCKET') . ';dbname=' . getenv('PCP_DB_NAME'), getenv('PCP_DB_USER'));
$identity = $db->query('SELECT CURRENT_USER()')->fetchColumn();
file_put_contents(getenv('PCP_UPLOADS') . '/job-run.txt', $identity . PHP_EOL, LOCK_EX);
