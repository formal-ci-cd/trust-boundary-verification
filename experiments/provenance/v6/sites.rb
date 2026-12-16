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

# Keep the v4 syntax categories. Inspect nodes only. The optional pass follows
# a single, previously defined step mapping and never evaluates tags.
expand = ARGV[3] == 'step-aliases'
selection = File.binread(ARGV.fetch(0))
raise unless Digest::SHA256.hexdigest(selection) == ARGV.fetch(2)
JSON.parse(selection)['sample'].each_with_index do |row, i|
  h = row.fetch('sha256')
  raise unless h.match?(/\A[a-f0-9]{64}\z/)
  body = File.binread(File.join(ARGV.fetch(1),h+'.yml'))
  raise unless Digest::SHA256.hexdigest(body) == h
  begin
    tree = Psych.parse(body)
    doc = tree && tree.root
    raise ArgumentError unless doc
  rescue Psych::Exception, ArgumentError => e
    puts JSON.generate(id: i, sha: h, sites: [], counts: {}, error: e.class.name)
    next
  end
  sites = []
  counts = Hash.new(0)
  anchors = Hash.new { |h, k| h[k] = [] }
  if expand
    doc.each do |node|
      if node.is_a?(Psych::Nodes::Alias)
        counts['references'] += 1
      elsif node.respond_to?(:anchor) && node.anchor
        anchors[node.anchor] << node
      end
    end
  end
  fields(fields(doc)['jobs']).each do |k, job|
    j = fields(job)
    counts['reusable'] += 1 if j.key?('uses')
    steps = j['steps']
    next unless steps.is_a?(Psych::Nodes::Sequence)
    steps.children.each_with_index do |st, n|
      via = expand && st.is_a?(Psych::Nodes::Alias)
      if via
        counts['step-references'] += 1
        prev = anchors[st.anchor].select { |x| x.end_line < st.start_line }
        if prev.length != 1 || !prev.first.is_a?(Psych::Nodes::Mapping)
          counts['unresolved-step'] += 1
          next
        end
        m = fields(prev.first)
      else
        m = fields(st)
      end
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
      flags << 'step-alias' if via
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
