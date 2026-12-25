# ----------------------------------------------------------------------------
#   WebQuiz | Checkout-local manual build configuration
# ----------------------------------------------------------------------------
#   Copyright (C) Andrew Mathas, University of Sydney
#
#   Distributed under the terms of the GNU General Public License (GPL),
#   version 3 or later. https://www.gnu.org/licenses/
#
#   This file is part of the WebQuiz system.
#   <Andrew.Mathas@sydney.edu.au>
# ----------------------------------------------------------------------------

# Compile the manual against this checkout, independently of user TeX links.
use Cwd qw(abs_path);
use File::Basename qw(dirname);
my $doc_dir = dirname(abs_path(__FILE__));
$ENV{'TEXINPUTS'} = ".:$doc_dir/../latex:" . ($ENV{'TEXINPUTS'} // '') . ':';
@default_files = ('webquiz.tex');
