# Extra lexical facets. Labels describe syntax only, never the result of a shell command.
require 'psych'
require 'digest'
require 'json'
def mapping(node)
  return {} unless node.is_a?(Psych::Nodes::Mapping)
  node.children.each_slice(2).map { |k,v| [scalar(k),v] }.to_h
end
def scalar(node)
  node.value if node.is_a?(Psych::Nodes::Scalar)
end

File.foreach(ARGV.fetch(0)) do |line|
  entry = JSON.parse(line)
  body = File.read('outputs/provenance-v2/files/' + entry['sha'] + '.yml')
  raise unless Digest::SHA256.hexdigest(body) == entry['sha']
  runs = {}
  paths = {}
  mapping(mapping(Psych.parse(body).root)['jobs']).each do |job, j|
    steps = mapping(j)['steps']
    next unless steps.is_a?(Psych::Nodes::Sequence)
    steps.children.each_with_index do |st, i|
      src = "jobs.#{job}.steps[#{i}]"
      step = mapping(st)
      if step.key?('run')
        script = scalar(step['run']).to_s
        flags = []
        flags << 'redirect' if script.match?(/(?:^|\s)(?:echo|printf)\b[^\n]*>/)
        flags << 'copy' if script.match?(/(?:^|[;&|\s])cp\s/)
        flags << 'read' if script.match?(/(?:^|[;&|\s])cat\s/)
        flags << 'build' if script.match?(/(?:^|[;&|\s])(?:make|cmake|gradle|mvn|dotnet build|cargo build|go build|(?:npm|pnpm|yarn) (?:run )?build)\b/)
        flags << 'branch' if script.match?(/(?:^|[;\s])if\s/)
        flags << 'other' if flags.empty?
        runs[src] = {labels: flags, line: st.start_line+1}
      end
      next unless entry['sites'].any? { |s| s['src'] == src }
      w = mapping(step['with'])
      p = scalar(w['path']).to_s
      marks = []
      marks << 'tmp' if p.match?(%r{^\s*!?\s*/tmp/})
      marks << 'other-absolute' if p.match?(%r{^\s*!?\s*/(?!tmp/)})
      marks << 'home' if p.match?(%r{^\s*!?\s*~/})
      marks << 'parent' if p.match?(%r{(?:^|/)\.\.(?:/|$)})
      marks += p.scan(/\$\{\{\s*(\w+)/).flatten.map(&:downcase).uniq.map { |x| %w[env github runner matrix steps needs inputs strategy vars].include?(x) ? x : 'other-expression' }
      marks << 'other' if marks.empty?
      paths[src] = {tags: marks, auto: scalar(w['package-manager-cache']).to_s.downcase == 'false'}
    end
  end
  raise if runs.size != entry['counts'].fetch('run',0)
  puts JSON.generate(id: entry['id'], runs: runs, paths: paths)
end
