# Managed by Parallax CP
root /opt/parallax-cp/current/public;
client_max_body_size 5m;
server_tokens off;
location = /transfers.js { try_files /transfers.js =404; }
location = /style.css { try_files /style.css =404; }
location = /parallax-mark.svg { try_files /parallax-mark.svg =404; }
location / {
    include fastcgi_params;
    fastcgi_param SCRIPT_FILENAME /opt/parallax-cp/current/public/index.php;
    fastcgi_param HTTP_PROXY "";
    fastcgi_pass unix:/run/php/parallax-dashboard.sock;
    fastcgi_read_timeout 105s;
}
