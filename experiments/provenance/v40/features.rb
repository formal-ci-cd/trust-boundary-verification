# Local structural census. No execution, interpolation, or YAML object loading.
require 'psych'
require 'json'
require 'digest'

def fields(node)
  return {} unless node.is_a?(Psych::Nodes::Mapping)
  node.children.each_slice(2).map { |k,v| [k.value,v] }.to_h
end

def text(node)
  node.is_a?(Psych::Nodes::Scalar) ? node.value.to_s : ''
end

def path_kinds(value)
  lines = value.lines.map(&:strip).reject { |s| s.empty? || s.start_with?('#') }
  lines.map do |s|
    path = s.sub(/^!/, '')
    case path
    when /\$\{\{\s*(github\.workspace|runner\.workspace)\s*\}\}/i then 'workspace-context'
    when /\$\{\{\s*runner\.temp/i then 'runner-temp'
    when /\$\{\{\s*(steps|needs)\./i then 'output'
    when /\$\{\{\s*matrix\./i then 'matrix'
    when /\$\{\{\s*env\./i then 'env'
    when /\$\{\{/ then 'other-expression'
    when /^~/ then 'home'
    when %r{^(/|[A-Za-z]:[\\/])} then 'absolute'
    when %r{(^|/)\.\.(/|$)} then 'parent'
    when /[*?\[]/ then 'glob'
    else 'literal'
    end
  end.uniq.sort
end

def dependencies(value, scopes, prev)
  # Classify only simple references. Never evaluate expressions, scripts or actions.
  value.scan(/\$\{\{(.*?)\}\}/m).flatten.map do |raw|
    part=raw.strip
    case part
    when /\Aenv\.([\w-]+)\z/i
      key=$1
      scope=scopes.detect { |_,f| f.key?(key) }
      next 'env-unresolved' unless scope
      node=scope[1][key]
      if !node.is_a?(Psych::Nodes::Scalar) || text(node).empty? || text(node).include?('$'+'{{')
        'env-indirect'
      else
        'env-literal-'+scope[0]
      end
    when /\Asteps\.([\w-]+)\.outputs\.[\w-]+\z/i
      key=$1
      producer=prev.select { |s| text(s['id'])==key }
      next 'step-unknown' unless producer.size==1
      producer.first.key?('run') ? 'step-run' : 'step-action'
    when /\Aneeds\./i then 'other-job'
    when /\Amatrix\./i then 'matrix'
    when /\A(?:github\.workspace|runner\.temp)\z/i then 'root'
    else 'other'
    end
  end.uniq.sort
end

root = ARGV.fetch(0)
JSON.parse(File.read(File.join(root, 'records.json'))).each do |row|
  body = File.binread(File.join(root, row.fetch('key'), 'input.yml'))
  raise 'input' unless Digest::SHA256.hexdigest(body)==row['source']
  sites = []
  tree = Psych.parse(body)
  doc = tree && tree.root
  anchors = Hash.new { |h,k| h[k]=[] }
  if doc
    doc.each { |n| anchors[n.anchor] << n if n.respond_to?(:anchor) && n.anchor && !n.is_a?(Psych::Nodes::Alias) }
  end
  fields(fields(doc)['jobs']).each do |name,job|
    steps=fields(job)['steps']
    next unless steps.is_a?(Psych::Nodes::Sequence)
    seen = []
    steps.children.each_with_index do |node,index|
      via=node.is_a?(Psych::Nodes::Alias)
      ref=node
      if via
        prior=anchors[node.anchor].select { |a| a.end_line<node.start_line }
        raise 'ambiguous alias' unless prior.size==1
        ref=prior.first
      end
      step=fields(ref)
      seen << step
      uses=text(step['uses'])
      next unless uses =~ %r{\Aactions/(upload-artifact(/merge)?|download-artifact|cache(/save|/restore)?|setup-(node|python|dotnet|go|java))@}i
      opts=fields(step['with'])
      scopes=[['step',fields(step['env'])],['job',fields(fields(job)['env'])],['workflow',fields(fields(doc)['env'])]]
      deps=dependencies(text(opts['path']),scopes,seen[0...-1])
      prior_env=seen[0...-1].any? { |s| text(s['run']).include?('GITHUB_ENV') }
      refs=text(opts['path']).scan(/\$\{\{\s*steps\.([\w-]+)\.outputs\.[\w-]+\s*\}\}/i).flatten
      marker=seen[0...-1].any? { |s| refs.include?(text(s['id'])) && text(s['run']).include?('GITHUB_OUTPUT') }
      tagged=opts.select{|k,n| text(n).include?('$'+'{{')}.keys
      sites << {prior_env:prior_env,output_marker:marker,src:"jobs.#{name}.steps[#{index}]",line:node.start_line+1,via:via,ref:uses,fields:opts.keys.sort,expr:tagged.sort,paths:path_kinds(text(opts['path'])),dependencies:deps,hashfiles:text(opts['key']).downcase.include?('hashfiles('),
                lookup_true:text(opts['lookup-only']).downcase=='true',archive_off:text(opts['archive']).downcase=='false', multi:text(opts['path']).lines.map(&:strip).count{|x| !x.empty? && !x.start_with?('#')}>1}
    end
  end
  puts JSON.generate(key:row['key'],sha:row['source'],sites:sites)
end
