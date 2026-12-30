#!/usr/local/cpanel/3rdparty/bin/perl
# Forced SSH command for a dedicated read-only PCP source key.
use strict;
use warnings;
use JSON::PP;
use Text::ParseWords qw(shellwords);
use File::Basename qw(dirname);
use Cwd qw(abs_path);

my ($server,@allowed)=@ARGV;
my $original=delete $ENV{SSH_ORIGINAL_COMMAND} // '';
die "Invalid source request.\n" if length($original)>512 || $original =~ /[\r\n\x00]/;
%ENV=(PATH=>'/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin', HOME=>'/root', LC_ALL=>'C');
my ($operation,$mode,$domain,$schema,@extra)=shellwords($original);
die "Unrecognized source request.\n" unless $operation && !@extra;
my $collector=dirname(abs_path($0)).'/cpanel-inventory.pl';
open my $capture,'-|',$^X,$collector,$server or die "Inventory unavailable.\n";
my $data; {local $/; $data=decode_json(<$capture>);}
close $capture or die "Inventory failed.\n";
my %allowed=map {$_=>1} @allowed;
my @sites=grep {!@allowed || $allowed{$_->{domain}}} @{$data->{sites}};
if ($operation eq 'pcp-inventory' && !defined $mode) {
    $data->{sites}=\@sites; print JSON::PP->new->canonical->encode($data),"\n";exit;
}
die "Invalid operation.\n" unless defined($domain) && ($mode eq 'archive' || $mode eq 'migrate');
my ($site)=grep {$_->{domain} eq $domain} @sites;
die "Site outside the authorized scope.\n" unless $site;
if ($operation eq 'pcp-sql' && defined $schema) {
    my @db=@{$site->{accountDatabases} || []};
    die "Schema outside the authorized account.\n" unless $schema =~ /\A[A-Za-z0-9_][A-Za-z0-9_\$-]{0,63}\z/ && grep {$_ eq $schema} @db;
    my $unpaired_sibling = grep {$_->{sourceAccount} eq $site->{sourceAccount} && !$allowed{$_->{domain}}} @{$data->{sites}};
    die "A partially paired account needs an unambiguous database mapping.\n" if @allowed && $unpaired_sibling && @db>1;
    my $dump=-x '/usr/bin/mysqldump' ? '/usr/bin/mysqldump' : '/usr/bin/mariadb-dump';
    my @opts=('--single-transaction','--quick','--skip-lock-tables','--no-tablespaces','--loose-set-gtid-purged=OFF','--hex-blob','--skip-dump-date');
    push @opts,('--routines','--events','--triggers') if $mode eq 'archive';
    exec {$dump} $dump,@opts,'--',$schema;die "Database dump unavailable.\n";
}
die "Invalid file request.\n" unless ($operation eq 'pcp-files' || $operation eq 'pcp-omissions') && !defined $schema;
my $account=$site->{sourceAccount};
my $root=$mode eq 'archive' ? $site->{filesRoot} : $site->{documentRoot};
die "Unverified site root.\n" unless defined $root;
my %omit;
for my $other (@{$data->{sites}}) {
    next if $other->{domain} eq $domain || $other->{sourceAccount} ne $account;
    for my $path ($other->{filesRoot},$other->{documentRoot}) {
        die "Unverified sibling directory.\n" unless defined $path && $path ne $root;
        $omit{substr($path,length($root)+1)}=1 if index($path,$root.'/')==0;
    }
}
if ($operation eq 'pcp-omissions') { print encode_json([sort keys %omit]),"\n";exit; }
my $shell=q{cd -P "$HOME" && base=$PWD && cd -P "./$1" && shift && case "$PWD/" in "$base"/*) exec /bin/tar --no-wildcards "$@" -cf - . ;; *) exit 1 ;; esac};
exec {'/usr/bin/sudo'} '/usr/bin/sudo','-n','-H','-u',$account,'--','/bin/sh','-c',$shell,'pcp',$root,map {'--exclude=./'.$_} sort keys %omit;
die "File capture unavailable.\n";
