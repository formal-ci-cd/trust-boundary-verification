# Lexical counts only. Psych nodes are not deserialized into application objects.
require 'psych'
require 'json'
require 'digest'

def fields(node)
  return {} unless node.is_a?(Psych::Nodes::Mapping)
  node.children.each_slice(2).map { |k, v| [scalar(k), v] }.to_h
end

def scalar(node)
  node.value if node.is_a?(Psych::Nodes::Scalar)
end

def shape(node)
  lines = scalar(node).to_s.lines.map(&:strip).reject { |l| l.empty? || l.start_with?('#') }
  tags = []
  tags << 'multi' if lines.length > 1
  tags << 'expr' if lines.any? { |l| l.include?('$' + '{{') }
  tags << 'glob' if lines.any? { |l| l.gsub(/\$\{\{.*?\}\}/, '') =~ /[*?\[]/ }
  tags << 'exclude' if lines.any? { |l| l.start_with?('!') }
  tags << 'empty' if lines.empty?
  tags.empty? ? 'literal' : tags.join('-')
end

selection = File.binread('outputs/provenance-study-v1/selection.json')
raise unless Digest::SHA256.hexdigest(selection) == 'ab36cd700d31fd712bdd8ee0fc0f8b6069d313af731cde42ee0b6005e265cc9f'
JSON.parse(selection)['sample'].each_with_index do |row, i|
  body = File.read("outputs/provenance-v2/files/#{row['sha256']}.yml")
  raise unless Digest::SHA256.hexdigest(body) == row['sha256']
  doc = Psych.parse(body).root
  sites = []
  counts = Hash.new(0)
  fields(fields(doc)['jobs']).each do |k, job|
    j = fields(job)
    counts['reusable'] += 1 if j.key?('uses')
    steps = j['steps']
    next unless steps.is_a?(Psych::Nodes::Sequence)
    steps.children.each_with_index do |st, n|
      m = fields(st)
      ref = scalar(m['uses'])
      if m.key?('run')
        counts['run'] += 1
        next
      end
      next unless ref
      unless ref =~ %r{\Aactions/(upload-artifact(/merge)?|download-artifact|cache(/save|/restore)?|setup-(node|python|dotnet|go|java))@}i
        counts['other'] += 1
        next
      end
      action = ref.split('@').first.downcase.split('/',2).last
      with = fields(m['with'])
      flags = []
      flags << 'matrix' if fields(j['strategy']).key?('matrix')
      flags << 'needs' if j.key?('needs')
      flags << 'step-if' if m.key?('if')
      flags << 'job-if' if j.key?('if')
      flags << 'expression-key' if scalar(with['key'] || with['name']).to_s.include?('$'+'{{')
      flags += %w[restore-keys lookup-only pattern artifact-ids run-id merge-multiple overwrite include-hidden-files].select { |f| with.key?(f) }
      cache = scalar(with['cache']).to_s.strip
      mode = if !with.key?('cache') then 'default'
             elsif cache.downcase == 'false' || cache.empty? then 'off'
             elsif cache.include?('$'+'{{') then 'expression'
             else 'explicit'
             end
      sites << {src: "jobs.#{k}.steps[#{n}]", line: st.start_line + 1, action: action, ref: ref, shape: shape(with['path']), flags: flags, mode: mode}
    end
  end
  puts JSON.generate(id: i, sha: row['sha256'], aliases: doc.each.any? { |e| e.is_a?(Psych::Nodes::Alias) }, sites: sites, counts: counts)
end
