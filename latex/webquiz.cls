% -----------------------------------------------------------------------
%   webquiz.cls | webquiz latex class file
% -----------------------------------------------------------------------
%
%   Copyright (C) Andrew Mathas, University of Sydney
%
%   Distributed under the terms of the GNU General Public License (GPL)
%               http://www.gnu.org/licenses/
%
%   This file is part of the WebQuiz system.
%
%   <Andrew.Mathas@sydney.edu.au>
% ----------------------------------------------------------------------

\NeedsTeXFormat{LaTeX2e}[2020/10/01]
\@ifl@t@r\fmtversion{2020/10/01}{}{%
  \ClassError{webquiz}{WebQuiz requires LaTeX 2020-10-01 or later}%
    {Update your TeX distribution before compiling this quiz.}%
  \endinput%
}

% load webquiz-ini style
\input{webquiz-ini.code}

% ----------------------------------------------------------------------
\ProvidesClass{webquiz}[\WebQuizReleaseDate\space Version \WebQuizIni{version}]

% initialise and then process document class options using pgfopts
\RequirePackage{etoolbox}
\RequirePackage{pgfopts}
\def\unknown@options{}%          unknown options are passed to article.cls
\def\WQ@HideSideMenu{DeFaUlT}%   side menu visible by default
\newif\ifWQ@Tikz\WQ@Tikzfalse%   true if tikz a document class option

\newif\ifWQ@Debugging  % for the debugging class option

% Validate author-supplied column counts before printing or writing quiz XML.
\ExplSyntaxOn
\cs_new_protected:Npn \WQ@SetColumns #1
  {
    \tl_set:Nx \l_tmpa_tl {#1}
    \tl_trim_spaces:N \l_tmpa_tl
    \exp_args:NnV \regex_match:nnTF { \A \+? 0* [1-9] [0-9]* \Z } \l_tmpa_tl
      { \exp_args:NnV \pgfkeyssetvalue {/webquiz~checker/columns~value} \l_tmpa_tl }
      { \PackageError{webquiz}{columns~must~be~a~positive~integer}
          {Use~columns=1,~columns=2,~and~so~on.} }
  }
\cs_new_protected:Npn \WQ@SetAnswerWidth #1
  {
    \tl_set:Nx \l_tmpa_tl {#1}
    \tl_trim_spaces:N \l_tmpa_tl
    \exp_args:NnV \regex_match:nnTF { \A ( [1-9] | [1-9][0-9] | 1[01][0-9] | 120 ) \Z } \l_tmpa_tl
      { \exp_args:NnV \pgfkeyssetvalue {/WQ@ClassOptions/answerwidth} \l_tmpa_tl }
      { \ClassError{webquiz}{answerwidth~must~be~an~integer~from~1~to~120}
          {Use~answerwidth=20,~for~example.} }
  }
\cs_new_protected:Npn \WQ@SetSolutionAfter #1
  {
    \tl_set:Nx \l_tmpa_tl {#1}
    \tl_trim_spaces:N \l_tmpa_tl
    \exp_args:NnV \regex_match:nnTF { \A ( [0-9] | [1-9][0-9] ) \Z } \l_tmpa_tl
      { \exp_args:NnV \pgfkeyssetvalue {/WQ@ClassOptions/solutionafter} \l_tmpa_tl }
      { \ClassError{webquiz}{solutionafter~must~be~an~integer~from~0~to~99}
          {Use~solutionafter=3,~for~example.} }
  }
% Keep values explicit: pgfkeys styles otherwise silently ignore =false.
\cs_new_protected:Npn \WQ@BooleanOption #1#2#3#4
  {
    \tl_set:Nx \l_tmpa_tl {#1}
    \tl_trim_spaces:N \l_tmpa_tl
    \tl_set:Nx \l_tmpa_tl { \exp_args:NV \str_lowercase:n \l_tmpa_tl }
    \str_case:VnF \l_tmpa_tl
      { {true}{#2} {false}{#3} }
      { \ClassError{webquiz}{#4~must~be~true~or~false}
          {Use~#4,~#4=true~or~#4=false.} }
  }
\cs_new_protected:Npn \WQ@SetStore #1
  {
    \tl_set:Nx \l_tmpa_tl {#1}
    \tl_trim_spaces:N \l_tmpa_tl
    \tl_set:Nx \l_tmpa_tl { \exp_args:NV \str_lowercase:n \l_tmpa_tl }
    \str_case:VnF \l_tmpa_tl
      {
        {local}{\pgfkeyssetvalue{/WQ@ClassOptions/store}{local}}
        {localstorage}{\pgfkeyssetvalue{/WQ@ClassOptions/store}{local}}
        {session}{\pgfkeyssetvalue{/WQ@ClassOptions/store}{session}}
        {sessionstorage}{\pgfkeyssetvalue{/WQ@ClassOptions/store}{session}}
      }
      { \ClassError{webquiz}{store~must~be~local~or~session}
          {Use~store=local~or~store=session.} }
  }
\cs_new_protected:Npn \WQ@SetTime #1
  {
    \tl_set:Nx \l_tmpa_tl {#1}
    \tl_trim_spaces:N \l_tmpa_tl
    \exp_args:NnV \regex_match:nnTF { \A \+? [0-9]+ \Z } \l_tmpa_tl
      { \exp_args:NnV \pgfkeyssetvalue {/WQ@ClassOptions/time} \l_tmpa_tl }
      { \ClassError{webquiz}{time_limit~must~be~a~nonnegative~integer}
          {Use~time=0~for~an~untimed~quiz,~or~a~whole~number~of~minutes.} }
  }
\ExplSyntaxOff
% Process the documentclass options using pgfkeys and \ProcessPgfOptions
% Any options that can be set in the webquizrc file should be given a
% value of DeFaUlT as this tells WebQuiz that the options have not been
% set in the LaTeX file and hence should revert to their default value.
\pgfkeys{/WQ@ClassOptions/.is family,
  /WQ@ClassOptions,
    % turn debugging on
    debugging/.code = {\WQ@BooleanOption{#1}{\WQ@Debuggingtrue}{\WQ@Debuggingfalse}{debugging}},
    debugging/.default = true,
    % pst2pdf
    pst2pdf/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{pst2pdf value=true, pst2pdfcomment={\textsc{WebQuiz} will process this quiz using \textbf{pst2pdf}}}}{\pgfkeysalso{pst2pdf value=false, pst2pdfcomment={}}}{pst2pdf}},
    pst2pdf/.default = true,
    pst2pdf value/.initial     = false,
    pst2pdfcomment/.initial    =,
    % feedback
    feedback/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{feedback value=true}}{\pgfkeysalso{feedback value=false}}{feedback}},
    feedback/.default = true,
    nofeedback/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{feedback value=false}}{\pgfkeysalso{feedback value=true}}{nofeedback}},
    nofeedback/.default = true,
    feedback value/.initial    = DeFaUlT,
    % language
    language/.initial          = DeFaUlT,
    % one page
    onepage/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{onepage value=true}}{\pgfkeysalso{onepage value=false}}{onepage}},
    onepage/.default = true,
    onepage value/.initial     = DeFaUlT,
    separatepages/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{onepage value=false}}{\pgfkeysalso{onepage value=true}}{separatepages}},
    separatepages/.default = true,
    % side menu
    showsidemenu/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{hidesidemenu value=false}}{\pgfkeysalso{hidesidemenu value=true}}{showsidemenu}},
    showsidemenu/.default = true,
    hidesidemenu/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{hidesidemenu value=true}}{\pgfkeysalso{hidesidemenu value=false}}{hidesidemenu}},
    hidesidemenu/.default = true,
    hidesidemenu value/.initial= DeFaUlT,
    % order of quiz questions
    fixedorder/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{shufflequestions value=false}}{\pgfkeysalso{shufflequestions value=true}}{fixedorder}},
    fixedorder/.default = true,
    shufflequestions value/.initial = DeFaUlT,
    % Explicit modes override both defaults, regardless of rc-file values.
    randomised/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{shufflequestions value=true, shuffleparts value=true}}{\pgfkeysalso{shufflequestions value=false, shuffleparts value=false}}{randomised}},
    randomised/.default = true,
    randomquestions/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{shufflequestions value=true, shuffleparts value=false}}{\pgfkeysalso{shufflequestions value=false, shuffleparts value=false}}{randomquestions}},
    randomquestions/.default = true,
    randomparts/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{shufflequestions value=false, shuffleparts value=true}}{\pgfkeysalso{shufflequestions value=false, shuffleparts value=false}}{randomparts}},
    randomparts/.default = true,
    % Published spelling retained for existing quizzes.
    randomorder/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{randomquestions=true}}{\pgfkeysalso{randomquestions=false}}{randomorder}},
    randomorder/.default = true,
    shuffleparts value/.initial= DeFaUlT,
    checkon/.is choice,
    checkon/button/.style = {checkon value=button},
    checkon/change/.style = {checkon value=change},
    checkon/.unknown/.code = {\ClassError{webquiz}{Invalid checkon value `#1'}{Use button, change}},
    checkon value/.initial = DeFaUlT,
    menustyle/.is choice,
    menustyle/auto/.style = {menustyle value=auto},
    menustyle/sidebar/.style = {menustyle value=sidebar},
    menustyle/drawer/.style = {menustyle value=drawer},
    menustyle/.unknown/.code = {\ClassError{webquiz}{Invalid menustyle value `#1'}{Use auto, sidebar, drawer}},
    menustyle value/.initial = DeFaUlT,
    layout/.is choice,
    layout/wide/.style = {layout value=wide},
    layout/reading/.style = {layout value=reading},
    layout/.unknown/.code = {\ClassError{webquiz}{Invalid layout value `#1'}{Use wide, reading}},
    layout value/.initial = DeFaUlT,
    showprogress/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{showprogress value=true}}{\pgfkeysalso{showprogress value=false}}{showprogress}},
    showprogress/.default = true,
    showprogress value/.initial = DeFaUlT,
    answerwidth/.code = {\WQ@SetAnswerWidth{#1}},
    answerwidth/.initial = DeFaUlT,
    solutionafter/.code = {\WQ@SetSolutionAfter{#1}},
    solutionafter/.initial = DeFaUlT,
    % theme
    theme/.initial             = DeFaUlT,
    thememenu/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{thememenu value=true}}{\pgfkeysalso{thememenu value=false}}{thememenu}},
    thememenu/.default = true,
    thememenu value/.initial = DeFaUlT,
    % tikz
    tikz/.code = {\WQ@BooleanOption{#1}{\global\WQ@Tikztrue}{\global\WQ@Tikzfalse}{tikz}},
    tikz/.default = true,
    % Private grading keeps model answers out of public browser files.
    markingmode/.is choice,
    markingmode/.default       = missing,
    markingmode/store/.style   = {markingmode value=store},
    markingmode/grade/.style    = {markingmode value=grade},
    markingmode/.unknown/.code = {\ClassError{webquiz}{Invalid marking mode `#1'}{Use markingmode=store or markingmode=grade.}},
    markingmode value/.initial = DeFaUlT,
    % Spaced spellings remain aliases; class option names lose their spaces.
    marking mode/.style        = {markingmode={#1}},
    marking mode/.default      = missing,
    % Reject the retired option: passing it to article could expose answers.
    external marking/.code     = {\ClassError{webquiz}{The external marking option is retired}{Use markingmode=grade instead.}},
    externalmarking/.style     = {external marking},
    externally marked/.style   = {external marking},
    externallymarked/.style    = {external marking},
    % API URL and output directories.
    markingapi/.initial        = DeFaUlT,
    marking api/.style         = {markingapi={#1}},
    webdirectory/.initial      = DeFaUlT,
    web directory/.style       = {webdirectory={#1}},
    apidirectory/.initial      = DeFaUlT,
    api directory/.style       = {apidirectory={#1}},
    % javascript session store
    store/.code = {\WQ@SetStore{#1}},
    store/.initial             = DeFaUlT,
    % add submit button to quiz page
    submit/.initial            = DeFaUlT,
    submit/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{submit value=true}}{\pgfkeysalso{submit value=false}}{submit}},
    submit/.default = true,
    submit value/.initial      = DeFaUlT,
    nosubmit/.code = {\WQ@BooleanOption{#1}{\pgfkeysalso{submit value=false}}{\pgfkeysalso{submit value=true}}{nosubmit}},
    nosubmit/.default = true,
    % time limit for timed quizzes: the default of 0 means the quiz is not timed
    time/.code = {\WQ@SetTime{#1}},
    time/.initial              = DeFaUlT,
    % unknown options are passed to the underlying article class
    .unknown/.code             = {\edef\unknown@options{\unknown@options,\pgfkeyscurrentname}}
}
\newcommand\WebQuizSettings[1]{\pgfkeysvalueof{/WQ@ClassOptions/#1}}

% Use pgfkeys to check for valid options for the choice environment and the
% answer comparisons. Unknown values produce a package diagnostic.
\pgfkeys{/webquiz checker/.is family, /webquiz checker,
  mode/.initial          = single,
  columns value/.initial = 1,
  columns/.code          = {\WQ@SetColumns{#1}},
  single/.style          = {mode=single},
  multiple/.style        = {mode=multiple},
  .unknown/.code         = {\PackageError{webquiz}{Invalid choice option}{Use single, multiple or columns= followed by a positive integer.}},
  comparison/.is choice,
  comparison/complex/.code      = \relax,
  comparison/expression/.code   = \relax,
  comparison/integer/.code      = \relax,
  comparison/lowercase/.code    = \relax,
  comparison/normalised/.code   = \relax,
  comparison/number/.code       = \relax,
  comparison/significant/.code  = \relax,
  comparison/string/.code       = \relax,
  comparison/.unknown/.code     = {\PackageError{webquiz}{Invalid answer comparison}{Use complex, expression, integer, lowercase, normalised, number, significant or string.}}
}

% now process the options
\ProcessPgfOptions{/WQ@ClassOptions}% process options
\LoadClass[\unknown@options]{article}% load article class with options

% Only class loading can forward options to article. A misspelt setting in
% the preamble must not disappear into a list of already-processed options.
\pgfkeys{/WQ@ClassOptions/.unknown/.code={%
  \ClassError{webquiz}{Unknown WebQuiz setting `\pgfkeyscurrentname'}%
    {Use WebQuiz settings in \string\WebQuizSetup. Put article options, such as 12pt, in \string\documentclass.}%
}}

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
\RequirePackage{xparse}
\RequirePackage{pgffor}

% Both class options and preamble settings can select the TeX4ht driver.
% Load TikZ immediately so that \usetikzlibrary can follow either form.
\newcommand\WQ@LoadTikz{%
  \ifWQ@Tikz
    \ifdefined\HCode
      \def\pgfsysdriver{pgfsys-dvisvgm4ht.def}%
    \fi
    \RequirePackage{tikz}%
  \fi
}
\WQ@LoadTikz

% Reuse the class keys, defaults and validation. Quiz-wide settings must be
% final before TeX4ht writes the opening XML element at \begin{document}.
\newcommand\WebQuizSetup[1]{%
  \pgfkeys{/WQ@ClassOptions/.cd,#1}%
  \WQ@LoadTikz
}
\@onlypreamble\WebQuizSetup

\newcommand\WQ@Error[1]{\PackageError{webquiz}{#1}%
  {Check the question, choice and feedback structure described in the WebQuiz manual.}}
\def\WQ@Debugging#1{\ifWQ@Debugging\typeout{Debugging: #1}\fi}

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
\RequirePackage{amsfonts,amsmath}
\RequirePackage{bbding}
\setlength{\parindent}{0pt}
\setlength{\parskip}{10pt}

% Macro to define a picture variant of \<command>. The latex version does
% nothing but the cfg version converts \<command> into an image

\newcommand\DisplayAsImage[2][]{\relax}

% Need to declare possible graphics extensions: see https://tex.stackexchange.com/questions/213461
% This is just placeholder - the real definition is used in the cfg file
%\newcommand\DeclareGraphicsExtensions[1]{}

% Macros for defining the university and department
\newcommand*{\DepartmentURL}[1]{\def\WQ@departmentURL{#1}}
\newcommand*{\Department}[1]{\def\WQ@department{#1}}

% University/instution - university included for backwards compatibility
\newcommand*{\InstitutionURL}[1]{\def\WQ@institutionURL{#1}}
\newcommand*{\Institution}[1]{\def\WQ@institution{#1}}
\newcommand*{\UniversityURL}[1]{\def\WQ@institutionURL{#1}}
\newcommand*{\University}[1]{\def\WQ@institution{#1}}

% Macros for defining the quiz web breadcrumbs using the unit code, name and
% URL. The names of these macros are chosen so as to be compatible with the
% in-house SMS package sms-uos.sty that specifies these for all units.
\newcommand*\UnitCode[1]{\def\uos@code{#1}}
\newcommand*\UnitName[1]{\def\uos@name{#1}}
\newcommand*\UnitURL[1]{\def\uos@url{#1}}
\newcommand*\QuizzesURL[1]{\def\WQ@quizzesUrl{#1}}
\newcommand*\BreadCrumb[1]{\def\WQ@breadcrumb{#1}}
\newcommand*\BreadCrumbs[1]{\def\WQ@breadcrumbs{#1}}

% Default values - the university and department defaults can also be
% set in the webquizrc file. The main purpose of these defaults is
% to remind the user to set them.
\UnitCode{Unit code?}
\UnitName{Unit name?}
\UnitURL{}
\QuizzesURL{DeFaUlT}
\BreadCrumb{}
\BreadCrumbs{DeFaUlT}
\Department{DeFaUlT}
\DepartmentURL{DeFaUlT}
\University{DeFaUlT}
\UniversityURL{DeFaUlT}

% Printed headers keep each field in its own column. A long title wraps
% instead of overlapping the unit code or disappearing beyond the paper.
\newsavebox\WQ@HeaderBox
\newcommand\WQ@QuizHeader{%
  \hbox to\textwidth{%
    \parbox[b]{0.20\textwidth}{\raggedright\uos@code}%
    \hfil\parbox[b]{0.56\textwidth}{\centering\textsc{\@title}}%
    \hfil\parbox[b]{0.20\textwidth}{\raggedleft Page \thepage}}%
}
\newcommand\WQ@SizeHeader{%
  \ifdefined\HCode\else%
    \ifx\@oddhead\WQ@QuizHeader%
      \sbox\WQ@HeaderBox{\WQ@QuizHeader}%
      \@tempdima=\dimexpr\ht\WQ@HeaderBox+\dp\WQ@HeaderBox\relax%
      \ifdim\@tempdima>\headheight%
        % Keep the lower text margin fixed when the header needs more room.
        \advance\textheight by\headheight%
        \headheight=\@tempdima%
        \advance\textheight by-\headheight%
      \fi%
    \fi%
  \fi%
}
\def\ps@quiz{\ps@empty
  \let\@oddhead=\WQ@QuizHeader%
  \let\@evenhead=\@oddhead
}
\def\ps@firstpage{\ps@empty}
\pagestyle{quiz}
\AtBeginDocument{\WQ@SizeHeader}


\def\@title{}
\def\maketitle{\vspace*{10mm}
  \begin{center}
    {\large\textsc{\@title}}%
  \end{center}
}
\AtBeginDocument{
  \maketitle%
  \def\title{\WQ@Error{\noexpand\title can only be used in the preamble}}
  \thispagestyle{firstpage}%
  \ifdefined\HCode\else\WebQuizSettings{pst2pdfcomment}\fi%
}

% -----------------------------------------------------------------------
% WebQuiz macros
% Define \WQ@XXXStart and \WQ@XXXEnd macros to avoid code duplication
% in webquiz.cfg. The following switches are used for syntax checking
% -----------------------------------------------------------------------

% These are all for error checking...
\newif\ifWQ@InFeedback
\newif\ifWQ@InAnswer
\newif\ifWQ@InChoice
\newif\ifWQ@InDiscussion
\newif\ifWQ@InItem
\newif\ifWQ@InQuestion
\newif\ifWQ@HasResponse
\newif\ifWQ@InQuizIndex
\newif\ifWQ@InWhenright
\newif\ifWQ@InWhenwrong
\newif\ifWQ@HasSolutions

% -----------------------------------------------------------------------
% the quizindex environment and \quiz macro
% -----------------------------------------------------------------------

% the quiz counter keeps track of the question numbers in a quizindex environement
\newcounter{quiz}
\renewcommand\thequiz{\arabic{quiz}}
\def\WQ@QuizStart{%
  \WQ@Debugging{Starting \noexpand\quiz...}%
  \ifWQ@InQuizIndex\else\WQ@Error{\noexpand\quiz must appear inside a quizindex environment}\fi%
  \refstepcounter{quiz}% increment the quiz counter for the URLs
}
\NewDocumentCommand\quiz{som}{%
  \WQ@QuizStart%
  \IfBooleanTF{#1}{\def\WQ@Quiz{}}{\def\WQ@Quiz{Quiz~\thequiz.\space}}%
  \IfNoValueTF{#2}{\def\WQ@url{quiz\thequiz.html}}{\def\WQ@url{#2}}%
  \leavevmode\medskip\newline%
  \WQ@Quiz #3\newline%
  \phantom{Quiz 10}\textit{URL}:\quad \WQ@url%
}

\def\WQ@QuizIndexStart{%
  \WQ@Debugging{Starting quizindex...}%
  \ifWQ@InQuestion\WQ@Error{quizindex cannot appear in a question environment}\fi%
  \ifWQ@InDiscussion\WQ@Error{quizindex environments cannot be inside a discussion environment}\fi
  \ifWQ@InQuizIndex\WQ@Error{quizindex environments cannot be nested}\fi%
  \global\WQ@InQuizIndextrue% Logical quiz state must survive ordinary TeX groups.
}
\def\WQ@QuizIndexEnd{\global\WQ@InQuizIndexfalse\WQ@Debugging{Ending quizindex...}}
\newenvironment{quizindex}{\WQ@QuizIndexStart\bigskip}{\WQ@QuizIndexEnd}

% -----------------------------------------------------------------------
% discussion environment
% -----------------------------------------------------------------------

\newcounter{discussion}

% \begin{dicussion}[short title][title -default-> Discussion]
\def\WQ@DiscussionStart{%
  \WQ@Debugging{Starting discussion...}%
  \ifWQ@InDiscussion\WQ@Error{discussion environments cannot be nested}\fi%
  \ifWQ@InQuestion\WQ@Error{discussion environments cannot be inside a question environment}\fi%
  \ifWQ@InQuizIndex\WQ@Error{discussion environments cannot be inside a quizindex environment}\fi%
  \global\WQ@InDiscussiontrue%
  \refstepcounter{discussion}%
  \WQ@RecordLabels%
}
\def\WQ@DiscussionEnd{\global\WQ@InDiscussionfalse\WQ@Debugging{Ending discussion...}}
\NewDocumentEnvironment{discussion}{O{Discussion}O{#1}}
    {\WQ@DiscussionStart\textbf{#1} (#2)}{\WQ@DiscussionEnd\par\bigskip}

% ---------------------------------------------------------------------------
% Cross referencing question and discussion environments
% ---------------------------------------------------------------------------

% Record quiz labels as they are defined in this run. An old .aux file must
% not hide a deleted label, and forward references must remain valid.
\ExplSyntaxOn
\seq_new:N \g__webquiz_defined_labels_seq
\seq_new:N \g__webquiz_used_labels_seq
\seq_new:N \g__webquiz_numbered_refs_seq
\tl_new:N \l__webquiz_reference_tl
\tl_new:N \l__webquiz_question_total_tl
\cs_new_protected:Npn \WQ@RecordLabel #1
  {
    \seq_gput_right:Nx \g__webquiz_defined_labels_seq {#1}
    \ifWQ@InDiscussion
      \cs_gset:cpx {WQ@label@#1} {-\arabic{discussion}}
    \else
      \cs_gset:cpx {WQ@label@#1} {\arabic{question}}
    \fi
  }
\cs_new_protected:Npn \WQ@RequireLabel #1
  { \seq_gput_right:Nx \g__webquiz_used_labels_seq {#1} }
\cs_new_protected:Npn \WQ@ValidateReference #1
  {
    \tl_set:Nx \l__webquiz_reference_tl {#1}
    \tl_trim_spaces:N \l__webquiz_reference_tl
    \exp_args:NnV \regex_match:nnTF { \A \+? 0* [1-9] [0-9]* \Z } \l__webquiz_reference_tl
      {
        \regex_replace_once:nnN { \A \+? 0* } {} \l__webquiz_reference_tl
        \cs_set:Npx \WQ@referenceTarget {\l__webquiz_reference_tl}
        \seq_gput_right:NV \g__webquiz_numbered_refs_seq \l__webquiz_reference_tl
      }
      {
        \PackageError{webquiz}{Qref~target~must~be~a~positive~integer}
          {Use~a~displayed~question~number,~for~example~\string\Qref{1}.}
        \cs_set:Npn \WQ@referenceTarget {0}
      }
  }
\cs_new_protected:Npn \__webquiz_reference_range_error:n #1
  {
    \PackageError{webquiz}{Qref~target~#1~does~not~identify~a~question}
      {The~quiz~contains~\arabic{question}~questions.~Check~the~number~passed~to~\string\Qref.}
  }
\cs_new_protected:Npn \WQ@CheckReferences
  {
    \seq_gremove_duplicates:N \g__webquiz_used_labels_seq
    \seq_map_inline:Nn \g__webquiz_used_labels_seq
      {
        \cs_if_exist:cF {WQ@label@##1}
          {\PackageError{webquiz}{Undefined~quiz~reference~`##1'}
            {Put~the~label~inside~a~question~or~discussion~in~this~quiz.}}
      }
    \tl_set:Nx \l__webquiz_question_total_tl {\arabic{question}}
    \seq_gremove_duplicates:N \g__webquiz_numbered_refs_seq
    \seq_map_inline:Nn \g__webquiz_numbered_refs_seq
      {
        \int_compare:nNnTF {\tl_count:n {##1}} > {\tl_count:N \l__webquiz_question_total_tl}
          {\__webquiz_reference_range_error:n {##1}}
          {
            \int_compare:nNnT {\tl_count:n {##1}} = {\tl_count:N \l__webquiz_question_total_tl}
              {
                \exp_args:NnNV \str_compare:nNnT {##1} > \l__webquiz_question_total_tl
                  {\__webquiz_reference_range_error:n {##1}}
              }
          }
      }
    % Separate numeric targets from printed label formatting and MathML.
    \if@filesw
    \seq_gremove_duplicates:N \g__webquiz_defined_labels_seq
    \seq_map_inline:Nn \g__webquiz_defined_labels_seq
      {
        \iow_now:Nx \@auxout
          {\token_to_str:N \newlabel {webquiz-target-##1} {{\use:c {WQ@label@##1}}{}}}
      }
    \fi
  }
\ExplSyntaxOff
\def\WQ@RecordLabels{%
  \let\WQ@savedLabel\label%
  \def\label##1{\WQ@RecordLabel{##1}\WQ@savedLabel{##1}}%
}
\AtEndDocument{\WQ@CheckReferences}

% \WQ@Ref{+ or -}[optional *][optional text]{mandatory label}
\NewDocumentCommand\WQ@ref{ m s o m }{%
\WQ@RequireLabel{#4}%
\fbox{\IfBooleanTF{#2}{link}{button} to \IfNoValueTF{#3}{#1 \ref{#4}}{``#3'' (#1 \ref{#4})}}%
}
\newcommand\dref{\WQ@ref{discussion}}
\newcommand\qref{\WQ@ref{question}}
\NewDocumentCommand\Qref{s O{#3} m}{%
  \WQ@ValidateReference{#3}%
  \fbox{\IfBooleanTF{#1}{link}{button} to ``#2'' (question number #3)}%
}

% -----------------------------------------------------------------------
% question environment
% -----------------------------------------------------------------------

% the question counter keeps track of the quiz question numbers
\newcounter{question}

\def\WQ@QuestionStart{%
  \WQ@Debugging{Starting question...}%
  \ifWQ@InDiscussion\WQ@Error{question environments cannot be inside a discussion environment}\fi%
  \ifWQ@InQuizIndex\WQ@Error{question environments cannot be inside a quizindex environment}\fi%
  \ifWQ@InQuestion\WQ@Error{question environments cannot be nested!}\fi%
  \global\WQ@HasResponsefalse%
  \global\WQ@InAnswerfalse%
  \global\WQ@InChoicefalse%
  \global\WQ@InItemfalse%
  \global\WQ@InQuestiontrue%
  \global\WQ@InFeedbackfalse%
  \global\WQ@InWhenrightfalse%
  \global\WQ@InWhenwrongfalse%
  \global\WQ@HasSolutionsfalse%
  \refstepcounter{question}%
  \WQ@RecordLabels%
}

\def\WQ@QuestionEnd{
  \ifWQ@HasResponse\else%
    \WQ@Error{Each question must contain a choice environment or an \noexpand\answer!}%
  \fi%
  \global\WQ@InQuestionfalse%
  \global\WQ@HasResponsefalse%
  \global\WQ@InAnswerfalse%
  \global\WQ@InChoicefalse%
  \global\WQ@InItemfalse%
  \global\WQ@InFeedbackfalse%
  \WQ@Debugging{Ending question...}%
}

\newenvironment{question}
  {\WQ@QuestionStart\bigskip\textbf{Question \arabic{question}.\newline}}
  {\par\bigskip\WQ@QuestionEnd}

% -----------------------------------------------------------------------
% choice environment, \correct and \incorrect choices and \feedback
% -----------------------------------------------------------------------

% the choice counter keeps track of the choices in a choice environment
\newcounter{choice}
% Bijective alphabetic labels continue (z), (aa), (ab), ... . The public
% \thechoice hook remains available for author-supplied label formats.
\ExplSyntaxOn
\cs_new:Npn \WQ@ChoiceLetters { \int_to_alph:n {\value{choice}} }
\ExplSyntaxOff
\renewcommand\thechoice{(\WQ@ChoiceLetters)}

\def\WQ@ChoiceStart#1{%
  \WQ@Debugging{Starting choice...}%
  \ifWQ@InQuestion\relax% Give a warning if we are not inside a question
  \else\WQ@Error{Choice environments must be contained in a question}%
  \fi%
  \ifWQ@InAnswer\WQ@Error{choice environments cannot contain an \noexpand\answer!}\fi%
  \ifWQ@InChoice\WQ@Error{choice environments cannot be nested}\fi%
  \ifWQ@HasResponse\WQ@Error{Each question can contain only one answer or choice environment}\fi%
  \global\WQ@HasResponsetrue%
  \global\WQ@InChoicetrue%
  \global\WQ@InItemfalse%
  \pgfkeys{/webquiz checker, #1}%
  \setcounter{choice}{0}% reset choice counter
}

\def\WQ@ChoiceEnd{%
  \ifWQ@InItem\else\WQ@Error{Choice environment with no choices!}\fi%
  \global\WQ@InChoicefalse%
  \global\WQ@InItemfalse%
  \global\WQ@InFeedbackfalse%
  \WQ@Debugging{Ending choice...}%
}

% \begin{choice}[choice type, number of columns] ... \end{choice} The
% allowed choice types are "single" or "multiple". The type and number
% of columns is allowed to appear in either order, so most of the fun
% and games below is sanity checking of the argunments.
\NewDocumentEnvironment{choice}{O{single}}{%
  \WQ@ChoiceStart{#1}%
  \leavevmode\newline%
  %(\textit{The choices will be printed in \pgfkeys{/webquiz checker/columns value} columns in the HTML version of the quiz})%
  \par%
  \setcounter{choice}{0}%
}{\WQ@ChoiceEnd}

\def\WQ@ItemStart{%
  \WQ@Debugging{Starting item...}%
  \ifWQ@InChoice\relax%
  \else\WQ@Error{\noexpand\correct and \noexpand\incorrect must be inside a choice environment}%
  \fi%
  \global\WQ@InItemtrue\global%
  \WQ@InFeedbackfalse%
  \refstepcounter{choice}%
}

\def\WQ@Item#1{\WQ@ItemStart\par\bigskip #1\quad\textit{Option} \thequestion\thechoice:\qquad}
\def\correct{\WQ@Item\CheckmarkBold}
\def\incorrect{\WQ@Item\XSolidBrush}

\def\WQ@FeedbackStart{%
  \WQ@Debugging{Starting feedback...}%
  \ifWQ@InItem\relax%
  \else\WQ@Error{Missing \noexpand\correct or \noexpand\incorrect}%
  \fi%
  \ifWQ@InFeedback\WQ@Error{Only one feedback per option is allowed!}\fi%
  \global\WQ@InFeedbacktrue%
}

\def\feedback{\WQ@FeedbackStart\leavevmode\medskip\newline\textit{Feedback:}\space}

% -----------------------------------------------------------------------
% The \answer macro and the feedback macros \whenRight, \whenWrong
% -----------------------------------------------------------------------

% supported answer comparisons
\def\WQ@AnswerStart#1{%
  \WQ@Debugging{Starting answer...}%
  \ifWQ@InQuestion\relax%
  \else\WQ@Error{\noexpand\answer must be contained in a question}%
  \fi%
  \ifWQ@InChoice\WQ@Error{You cannot have \noexpand\answer inside a choice environment}\fi%
  \ifWQ@InAnswer\WQ@Error{Each question can contain only one \noexpand\answer command}\fi%
  \ifWQ@HasResponse\WQ@Error{Each question can contain only one answer or choice environment}\fi%
  \pgfkeys{/webquiz checker/comparison/#1}%
  \global\WQ@HasResponsetrue%
  \global\WQ@InAnswertrue%
  \global\WQ@InWhenrightfalse%
  \global\WQ@InWhenwrongfalse%
}

% Measure once, then reuse the same typeset material. Unboxing a long
% answer into a paragraph allows line breaks without evaluating its macros
% twice; short answers retain their compact boxes.
\newcommand\WQ@AnswerBox[1]{%
  \begingroup%
  \sbox\@tempboxa{#1}%
  \@tempdima=\dimexpr\linewidth-2\fboxsep-2\fboxrule\relax%
  \ifdim\wd\@tempboxa>\@tempdima%
    \fbox{\parbox[t]{\@tempdima}{\raggedright\unhbox\@tempboxa}}%
  \else%
    \fbox{\usebox\@tempboxa}%
  \fi%
  \endgroup%
}
\NewDocumentCommand\answer{s O{string} m}{%
  \WQ@AnswerStart{#2}%
  \leavevmode\bigskip\newline%
  \IfBooleanTF{#1}{\WQ@AnswerBox{\textit{(#2 comparison):}\quad#3}}%
                  {\WQ@AnswerBox{\textit{Answer (#2 comparison):}\quad#3}}%
}

% Alternative models share the primary answer's comparison and feedback.
\newcommand\WQ@AlternativeStart{%
  \ifWQ@InAnswer\else\WQ@Error{\string\accept must follow \string\answer in a question}\fi%
}
\newcommand\accept[1]{%
  \WQ@AlternativeStart%
  \par\smallskip\textit{Also accept:}\quad\WQ@AnswerBox{#1}%
}

\def\WQ@WhenStart#1{%
  \WQ@Debugging{Starting when#1...}%
  \ifWQ@InAnswer\relax\else\WQ@Error{missing \noexpand\answer}\fi%
  \ifbool{WQ@InWhen#1}{%
    \WQ@Error{Only one \noexpand\when#1 per question is allowed!}%
  }{}%
  \global\booltrue{WQ@InWhen#1}%
}

\def\WQ@When#1{\WQ@WhenStart{#1}\leavevmode\medskip\newline\textit{Feedback when #1:}\space}
\def\whenRight{\WQ@When{right}}
\def\whenWrong{\WQ@When{wrong}}

% -----------------------------------------------------------------------
% solutions environment: a worked solution at the end of a question
% -----------------------------------------------------------------------

\def\WQ@SolutionsStart{%
  \WQ@Debugging{Starting solutions...}%
  \ifWQ@InQuestion\else\WQ@Error{solutions environments must be contained in a question}\fi%
  \ifWQ@InChoice\WQ@Error{solutions environments must come after the choice environment}\fi%
  \ifWQ@HasResponse\else\WQ@Error{solutions environments must come after the \noexpand\answer or choice environment}\fi%
  \ifWQ@HasSolutions\WQ@Error{Only one solutions environment per question is allowed}\fi%
  \global\WQ@HasSolutionstrue%
}
\def\WQ@SolutionsEnd{\WQ@Debugging{Ending solutions...}}

\newenvironment{solutions}
  {\WQ@SolutionsStart\par\medskip\noindent\textit{Solution:}\space\ignorespaces}
  {\par\WQ@SolutionsEnd}

\endinput
%% End of file `webquiz.cls'.
