# Compile the manual against this checkout, independently of user TeX links.
use Cwd qw(abs_path);
use File::Basename qw(dirname);
my $doc_dir = dirname(abs_path(__FILE__));
$ENV{'TEXINPUTS'} = "$doc_dir/../latex:" . ($ENV{'TEXINPUTS'} // '') . ':';
@default_files = ('webquiz.tex');
