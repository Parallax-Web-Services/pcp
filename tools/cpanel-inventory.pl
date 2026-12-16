#!/usr/bin/env perl
use strict;
use warnings;
use Cwd qw(abs_path);
use JSON::PP;
use POSIX qw(strftime);
use Sys::Hostname;
use Socket qw(AF_INET AF_INET6 inet_pton);

# Run with cPanel's bundled Perl. Only account and virtual-host metadata are read.
my $server = shift || hostname();
sub domain { defined $_[0] && !ref $_[0] && $_[0] =~ /\A[a-z0-9][a-z0-9.-]*\.[a-z0-9-]+\z/i }
sub web_alias { domain($_[0]) || (defined $_[0] && !ref $_[0] && $_[0] =~ /^\*\.(.+)$/ && domain($1)) }
die "Supply the source server hostname.\n" unless domain($server);
sub json_file {
    my ($path) = @_;
    return {} unless -f $path && -s $path <= 8 * 1024 * 1024;
    open my $f, '<', $path or return {};
    local $/; return eval { decode_json(<$f>) } || {};
}
sub fields {
    my ($path,$sep) = @_; my %f;
    if (open my $in, '<', $path) {
        while (<$in>) { chomp; my ($k,$v)=split /$sep/, $_, 2; next unless defined $v; $v =~ s/^\s+|\s+$//g; $f{$k}=$v; }
    }
    return \%f;
}
sub names { ref($_[0]) eq 'ARRAY' ? @{$_[0]} : ref($_[0]) eq 'HASH' ? keys %{$_[0]} : () }
sub ip { defined $_[0] && !ref $_[0] && (inet_pton(AF_INET,$_[0]) || inet_pton(AF_INET6,$_[0])) }
my %nat;
if (open my $in, '<', '/var/cpanel/cpnat') {
    while (<$in>) { my ($local,$public)=split; $nat{$local}=$public if ip($local) && ip($public); }
}
my @sites;
for my $file (sort glob('/var/cpanel/users/*')) {
    next unless -f $file && !-l $file && $file =~ m{/([a-z][a-z0-9_]{0,31})$};
    my $account=$1;
    my $record=fields($file,'=');
    my $primary=lc($record->{DNS}||'');
    next unless domain($primary);
    my $home=(getpwnam($account))[7] or die "No home for $account.\n";
    $home=abs_path($home) or die "Missing home for $account.\n";
    my $dir="/var/cpanel/userdata/$account";
    my $main=json_file("$dir/main.cache");
    if (!keys %$main && -f "$dir/main") {
        $main = eval { require CPAN::Meta::YAML; CPAN::Meta::YAML->read("$dir/main")->[0] } || {};
    }
    # The virtual host for an addon domain can be recorded under its cPanel subdomain.
    die "Missing cPanel vhost index for $account.\n" unless ref($main) eq 'HASH' && keys %$main;
    my %addons=ref($main->{addon_domains}) eq 'HASH' ? %{$main->{addon_domains}} : ();
    my %internal=map {lc($_)=>1} grep {domain($_)} values %addons;
    my @sub=grep {domain($_) && !$internal{lc($_)}} names($main->{sub_domains});
    my @rows=([$primary,$primary],map {[$_,$addons{$_}]} grep {domain($_) && domain($addons{$_})} sort keys %addons);
    push @rows, map {[$_,$_]} sort @sub;
    my $dbs=json_file("/var/cpanel/databases/$account.json");
    my $mapped = ref($dbs->{MYSQL}) eq 'HASH' && ref($dbs->{MYSQL}{dbs}) eq 'HASH';
    my @schemas=$mapped ? sort keys %{$dbs->{MYSQL}{dbs}} : ();
    my %seen;
    for my $pair (@rows) {
        my ($name,$vhost)=map {lc $_} @$pair;
        next if $seen{$name}++;
        my $data=json_file("$dir/$vhost.cache");
        $data=fields("$dir/$vhost", ':') unless $data->{documentroot};
        my $root=$data->{documentroot} || ($name eq $primary ? "$home/public_html" : '');
        $root=length($root) ? abs_path($root) : undef;
        my $relative=defined($root) && index($root,"$home/")==0 ? substr($root,length($home)+1) : undef;
        my $files_root=$relative;
        if (defined($relative) && $relative =~ m{^(.+)/[^/]+$} && -f "$root/../artisan" && -f "$root/../bootstrap/app.php") {
            $files_root=$1;
        }
        my @configured=split /\s+/, ($data->{serveralias}||'');
        push @configured, names($main->{parked_domains}) if $name eq $primary;
        push @configured,$vhost if $name ne $vhost;
        my %aliases=map {lc($_)=>1} grep {web_alias($_) && !/^(?:mail|cpanel|whm|webmail|autodiscover|cpcontacts|cpcalendars|webdisk)\./i} @configured;
        delete $aliases{$name};
        my %ips;
        for my $family (['ip','IP',AF_INET], ['ipv6','IPV6',AF_INET6]) {
            for my $value ($data->{$family->[0]}, $record->{$family->[1]}) {
                next unless defined $value;
                my @found;
                for my $address (ref($value) eq 'ARRAY' ? @$value : split(/[\s,]+/,$value)) {
                    $address =~ s{/\d+$}{};
                    push @found, $nat{$address} || $address if inet_pton($family->[2],$address);
                }
                @ips{@found} = (1) x @found;
                last if @found;
            }
        }
        push @sites, {domain=>$name, aliases=>[sort keys %aliases], sourceAccount=>$account,
                      documentRoot=>$relative, filesRoot=>$files_root, sourceAddresses=>[sort keys %ips],
                      accountDatabases=>($mapped ? \@schemas : undef)};
    }
}
die "No cPanel sites found.\n" unless @sites;
print JSON::PP->new->canonical->encode({format=>'parachute.hosting-migration.v1', source=>'cPanel / WHM',
    sourceServer=>lc($server), destination=>'Parallax Control Panel', inventoryType=>'local-capture',
    createdAt=>strftime('%Y-%m-%dT%H:%M:%SZ',gmtime), sites=>\@sites}),"\n";
